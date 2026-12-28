// Exercise the installed GraphQL clients over real sockets, including an idle source.
import {spawn} from 'node:child_process'
import {once} from 'node:events'
import {setTimeout as wait} from 'node:timers/promises'
import assert from 'node:assert/strict'
import {readFileSync,readdirSync} from 'node:fs'
import {createClient} from 'graphql-ws'
import {createClient as createSSE} from 'graphql-sse'
import WebSocket from 'ws'
import {buildSchema,experimentalExecuteIncrementally,parse} from 'graphql-reference'
import {ApolloClient, ApolloLink, HttpLink, InMemoryCache, gql} from '@apollo/client/core'
import {toArray,lastValueFrom} from 'rxjs'

async function reference(source) {
  const result = await experimentalExecuteIncrementally({
    schema:buildSchema('type Query { nums:[Int!]! online:Boolean! }'),
    rootValue:{nums:[1,2,3],online:true},document:parse(source)
  })
  const parts=[result.initialResult]
  for await (const part of result.subsequentResults) parts.push(part)
  return JSON.parse(JSON.stringify(parts))
}

const port = Number(process.env.PORT || 4317)
const url = `ws://127.0.0.1:${port}/graphql`
const workerQueries = process.env.WORKER_QUERIES === '1'
const workers = workerQueries || process.env.WORKER_SUBSCRIPTIONS === '1'
const mode = workerQueries ? 'all-workers' : workers ? 'workers' : 'reactor'
const child = spawn(process.argv[2], [String(port),mode], {stdio:'inherit'})
const exited = once(child,'exit')
const soakMs = Number(process.env.SOAK_MS || 0)
assert(Number.isSafeInteger(soakMs) && soakMs>=0)
const timer = setTimeout(() => { child.kill(); process.exit(1) }, 120000+soakMs)
const options = {url,webSocketImpl:WebSocket,retryAttempts:0,connectionParams:{token:'test'}}
const client = createClient(options)
const http = async query => (await fetch(url.replace('ws:', 'http:'), {
  method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({query})
})).json()
async function until(check) {
  for(let i=0;i<100;i++) {
    if(await check().catch(()=>false)) return
    await wait(20)
  }
  throw Error('condition timed out')
}
async function closeCode(messages, expected) {
  const ws = new WebSocket(url,'graphql-transport-ws')
  const closed = once(ws,'close')
  await once(ws,'open')
  for (const message of messages) ws.send(JSON.stringify(message))
  assert.equal((await closed)[0],expected)
}
async function connect() {
  const peer = new WebSocket(url,'graphql-transport-ws')
  await once(peer,'open')
  const ack = once(peer,'message')
  const text = JSON.stringify(init)
  peer.send(text.slice(0,8), {fin:false})
  peer.send(text.slice(8), {fin:true})
  assert.deepEqual(JSON.parse((await ack)[0]),{type:'connection_ack'})
  return peer
}
const init = {type:'connection_init',payload:options.connectionParams}
const idle = {type:'subscribe',id:'a',payload:{query:'subscription{idle}'}}
async function collect(source,query) {
  const items = []
  for await(const result of source.iterate({query})) items.push(result)
  return items
}
try {
  await until(async()=> (await http('{online}')).data.online)
  if(workerQueries) {
    // Once the last worker completes a query, its slot must be reusable
    // immediately, even with seven other workers held by idle readers.
    const peer=await connect()
    try {
      for(let i=0;i<7;i++)peer.send(JSON.stringify({...idle,id:String(i)}))
      await until(async()=> (await http('{active}')).data.active===7)
      for(let i=0;i<64;i++) {
        await assert.rejects(collect(client,'{missing}'),e=>e[0].extensions.code==='GRAPHQL_VALIDATION_FAILED')
        assert.deepEqual(await collect(client,'{online}'),[{data:{online:true}}])
      }
    } finally { peer.terminate() }
    await until(async()=> (await http('{active}')).data.active===0)
  }
  await closeCode([],4408)
  await closeCode([idle],4401)
  await closeCode([{type:'connection_init'}],4403)
  await closeCode([init,init],4429)
  await closeCode([init,idle,idle],4409)
  await closeCode([init,{type:'unknown'}],4400)
  await closeCode([init,{type:'ping',payload:{value:'x'.repeat(9000)}}],1009)
  await closeCode([init,{type:'subscribe',id:'large',payload:{query:`{${'x'.repeat(5000)}:online}`}}],1013)
  const many = await Promise.all(Array.from({length:32},connect))
  const pong = many.map(peer => once(peer,'message'))
  const pingStart = performance.now()
  for(const peer of many)peer.send('{"type":"ping"}')
  for(const [message] of await Promise.all(pong))assert.deepEqual(JSON.parse(message),{type:'pong'})
  console.log('32 concurrent connections, ping round ms', (performance.now()-pingStart).toFixed(2))
  for(const peer of many)peer.close()
  const ws = new WebSocket(url,'graphql-transport-ws')
  const received = []
  ws.on('message',bytes=>received.push(JSON.parse(bytes)))
  await once(ws,'open')
  for(const m of [init,idle,{type:'ping',payload:{n:1}}]) ws.send(JSON.stringify(m))
  await until(async()=>received.length===2)
  assert.deepEqual(received,[{type:'connection_ack'},{type:'pong',payload:{n:1}}])
  await until(async()=> (await http('{active}')).data.active===1)
  ws.send(JSON.stringify({type:'complete',id:'a'}))
  await until(async()=> (await http('{active}')).data.active===0)
  // Reuse one protocol ID immediately after cancelling a partially read list.
  for(let i=0;i<8;i++){
    received.length=0
    ws.send(JSON.stringify({type:'subscribe',id:'a',payload:{query:'{live @stream(initialCount:1)}'}}))
    await until(async()=>received.length===1)
    assert.deepEqual(received[0].payload.data,{live:[1]})
    ws.send(JSON.stringify({type:'complete',id:'a'}))
    ws.send(JSON.stringify({type:'subscribe',id:'a',payload:{query:'{online}'}}))
    await until(async()=>received.some(m=>m.type==='complete'))
    assert.deepEqual(received.slice(1),[
      {id:'a',type:'next',payload:{data:{online:true}}},{id:'a',type:'complete'}
    ])
    await until(async()=> (await http('{active}')).data.active===0)
    assert.equal((await http('mutation{publish}')).data.publish,false)
  }
  ws.close()
  // A gathered async sibling owns a handle even while a list prefix waits.
  for(let i=0;i<4;i++){
    const peer=await connect()
    peer.send(JSON.stringify({type:'subscribe',id:'x',payload:{query:'{live slow}'}}))
    await until(async()=> (await http('{active}')).data.active===(workerQueries?2:1))
    peer.terminate()
    await until(async()=> (await http('{active}')).data.active===0)
    assert.equal((await http('mutation{publish}')).data.publish,false)
  }
  const busy=new WebSocket(url,'graphql-transport-ws')
  const errors=[]
  busy.on('message',data=>{const m=JSON.parse(data);if(m.type==='error')errors.push(m)})
  await once(busy,'open')
  busy.send(JSON.stringify(init))
  for(let i=0;i<8;i++)busy.send(JSON.stringify({...idle,id:String(i)}))
  await until(async()=> (await http('{active}')).data.active===8)
  if(workers) await assert.rejects(collect(client,'subscription{count}'), e=>e[0].extensions.code==='OVERLOADED')
  else assert.deepEqual(await collect(client,'subscription{count}'),[{data:{count:1}},{data:{count:2}}])
  if(workerQueries) {
    await assert.rejects(collect(client,'{online}'),e=>e[0].extensions.code==='OVERLOADED')
    busy.terminate()
    await until(async()=> (await http('{active}')).data.active===0)
  }
  const live = client.iterate({query:'{live @stream(initialCount:1) ... @defer {online}}'})
  assert.deepEqual((await live.next()).value.data,{live:[1]})
  const sibling=(await live.next()).value
  assert.deepEqual(sibling.incremental,[{id:'1',data:{online:true}}])
  assert.deepEqual(sibling.completed,[{id:'1'}])
  assert.deepEqual(await collect(client,'{online}'),[{data:{online:true}}])
  assert.equal((await http('mutation{publish}')).data.publish,true)
  assert.deepEqual((await live.next()).value.incremental,[{id:'0',items:[2]}])
  assert.deepEqual((await live.next()).value,{completed:[{id:'0'}],hasNext:false})
  assert.equal((await live.next()).done,true)
  console.log('Saturation, ID reuse and deferred sibling delivery verified:',mode)
  if(!workerQueries) busy.terminate()
  await until(async()=> (await http('{active}')).data.active===0)
  assert.deepEqual(errors,[])
  const expected = [{data:{n:1}},{data:{n:2}}]
  const query = 'subscription{n:count}'
  const pair = await Promise.all([collect(client,query),collect(client,'{online}')])
  assert.deepEqual(pair,[expected,[{data:{online:true}}]])
  await assert.rejects(collect(client,'subscription{missing}'))
  await assert.rejects(collect(client,'{missing}'),e=>e[0].extensions.code==='GRAPHQL_VALIDATION_FAILED')
  const trials=Number(process.env.TRIALS || 100)
  assert(Number.isSafeInteger(trials) && trials>0 && trials%4===0,'TRIALS must be a positive multiple of four')
  const streamQuery='{nums @stream(initialCount:1)}'
  const deferQuery='{... @defer(label:"a"){online}}'
  const streamed=await reference(streamQuery)
  const deferred=await reference(deferQuery)
  assert.deepEqual(await collect(client,streamQuery),streamed)
  assert.deepEqual(await collect(client,deferQuery),deferred)
  const nestedQuery='{online viewer{p:posts @stream(initialCount:1){title author c:comments @stream(initialCount:1)}}}'
  const nested=await collect(client,nestedQuery)
  assert.deepEqual(nested[0].data,{online:true,viewer:{p:[{title:"A",author:"user:reader",c:["A:0"]}]}})
  const paths=new Map()
  const delivered=[]
  for(const part of nested) {
    assert.equal(part.errors,undefined)
    for(const {id,path} of part.pending??[]) {
      assert(!paths.has(id))
      paths.set(id,path)
    }
    for(const {id,items} of part.incremental??[]) delivered.push([paths.get(id),items])
    for(const {id,errors} of part.completed??[]) {
      assert.equal(errors,undefined)
      assert(paths.delete(id))
    }
    assert.equal(part.hasNext,paths.size>0)
  }
  assert.deepEqual(delivered.sort(),[
    [['viewer','p'],[{title:"B",author:"user:reader",c:["B:0"]}]],
    [['viewer','p',0,'c'],['A:1']],
    [['viewer','p',1,'c'],['B:1']],
  ].sort())
  assert.equal(paths.size,0)
  // Four independent worker mailboxes can exceed the socket budget if
  // combined into one write. Each operation must preserve its own patch order.
  const nestedTrials=Number(process.env.NESTED_TRIALS || 4)
  assert(Number.isSafeInteger(nestedTrials) && nestedTrials>0 && nestedTrials%4===0)
  async function measureNested(transport,run) {
    const start=performance.now()
    for(let i=0;i<nestedTrials;i+=4) {
      const results=await Promise.all(Array.from({length:4},()=>run(nestedQuery)))
      for(const r of results) assert.deepEqual(r,nested)
    }
    const elapsed=performance.now()-start
    if(process.env.NESTED_TRIALS) console.log(transport,'nested queries/s',Math.round(nestedTrials*1000/elapsed),'payloads/query',nested.length)
  }
  const start=performance.now()
  for(let i=0;i<trials;i+=4) {
    const results=await Promise.all(Array.from({length:4},()=>collect(client,query)))
    for (const r of results) assert.deepEqual(r,expected)
  }
  console.log('WS checked events/s',Math.round(2*trials*1000/(performance.now()-start)))
  await measureNested('WS',q=>collect(client,q))
  console.log(readFileSync(`/proc/${child.pid}/status`,'utf8').match(/VmHWM:.*$/m)[0])
  await client.dispose()
  const endpoint=url.replace('ws:','http:')
  const accept='multipart/mixed;incrementalSpec=v0.2, application/graphql-response+json, application/json'
  const headers={accept,authorization:'Bearer test','content-type':'application/json'}
  const link=new HttpLink({uri:endpoint,headers})
  const apollo=new ApolloClient({link,cache:new InMemoryCache()})
  const parts=source=>lastValueFrom(ApolloLink.execute(link,{query:gql(source)},{client:apollo}).pipe(toArray()))
  const post=(query,extra={})=>fetch(endpoint,{method:'POST',headers:{...headers,...extra},body:JSON.stringify({query})})
  assert.equal((await post(streamQuery,{authorization:''})).status,403)
  assert.equal((await post(streamQuery,{accept:'multipart/mixed;incrementalSpec=v0.1'})).status,406)
  const ordinary=await post('{online}',{accept:'application/json, multipart/mixed;q=0.1'})
  assert.match(ordinary.headers.get('content-type'),/^application\/json/)
  assert.deepEqual(await ordinary.json(),{data:{online:true}})
  const noMime=await post('{online}',{accept:'multipart/mixed;q=0,application/json'})
  assert.deepEqual(await noMime.json(),{data:{online:true}})
  assert.equal((await post(query)).status,400)
  assert.deepEqual(await parts(deferQuery),deferred)
  assert.deepEqual(await parts(streamQuery),streamed)
  assert.deepEqual(await parts(nestedQuery),nested)
  const slow=await post('{online ... @defer {slow}}')
  const reader=slow.body.getReader()
  const decoder=new TextDecoder()
  let prefix=''
  while(!prefix.includes('"hasNext":true')){
    const next=await reader.read()
    assert(!next.done,'missing initial part')
    prefix+=decoder.decode(next.value,{stream:true})
  }
  assert(!prefix.includes('"slow":') && prefix.includes('"online":true'))
  // The worker path also holds an operation permit during the slow read.
  assert.equal((await http('{active}')).data.active,workerQueries?2:1,'first part must precede completion')
  await reader.cancel()
  await until(async()=> (await http('{active}')).data.active===0)
  assert.equal((await parts('{missing}'))[0].errors[0].extensions.code,'GRAPHQL_VALIDATION_FAILED')
  const mimeStart=performance.now()
  for(let i=0;i<trials;i+=4) {
    const results=await Promise.all(Array.from({length:4},()=>parts(streamQuery)))
    for(const r of results) assert.deepEqual(r,streamed)
  }
  console.log('Multipart Apollo checked payloads/s',Math.round(2*trials*1000/(performance.now()-mimeStart)))
  await measureNested('Multipart',parts)
  const sse=createSSE({url:endpoint,headers:{authorization:'Bearer test'},retryAttempts:0})
  const denied=await fetch(endpoint,{method:'POST',headers:{accept:'text/event-stream','content-type':'application/json'},body:JSON.stringify({query})})
  assert.equal(denied.status,403)
  assert.deepEqual(await collect(sse,query),expected)
  assert.deepEqual(await collect(sse,deferQuery),deferred)
  assert.deepEqual(await collect(sse,nestedQuery),nested)
  console.log('Nested typed streams and author lookups verified over WS, Apollo multipart and SSE')
  const patchStart=performance.now()
  for(let i=0;i<trials;i+=4) {
    const results=await Promise.all(Array.from({length:4},()=>collect(sse,streamQuery)))
    for(const r of results) assert.deepEqual(r,streamed)
  }
  console.log('Incremental checked payloads/s',Math.round(2*trials*1000/(performance.now()-patchStart)))
  assert((await collect(sse,'subscription{missing}'))[0].errors.length>0)
  const cancel=sse.subscribe(idle.payload,{next(){assert.fail()},error(e){throw e},complete(){}})
  await until(async()=> (await http('{active}')).data.active===1)
  cancel()
  await until(async()=> (await http('{active}')).data.active===0)
  const sseStart=performance.now()
  for(let i=0;i<trials;i+=4) {
    const results=await Promise.all(Array.from({length:4},()=>collect(sse,query)))
    for(const r of results) assert.deepEqual(r,expected)
  }
  console.log('SSE checked events/s',Math.round(2*trials*1000/(performance.now()-sseStart)))
  await measureNested('SSE',q=>collect(sse,q))
  console.log(readFileSync(`/proc/${child.pid}/status`,'utf8').match(/VmHWM:.*$/m)[0])
  sse.dispose()
  const resources=()=>({
    fds:readdirSync(`/proc/${child.pid}/fd`).length,
    rss:Number(readFileSync(`/proc/${child.pid}/status`,'utf8').match(/VmRSS:\s+(\d+)/)[1])
  })
  const full=await Promise.all(Array.from({length:40},connect))
  const refused=await post(streamQuery)
  assert.equal(refused.status,503,'shared connection limit')
  await refused.text()
  assert.equal((await http('{active}')).data.active,0)
  await Promise.all(full.map(peer=>{const done=once(peer,'close');peer.close();return done}))
  const cycles=Number(process.env.CHURN || 5)
  const warmup=Number(process.env.CHURN_WARMUP || 0)
  assert(Number.isSafeInteger(cycles) && cycles>0)
  assert(Number.isSafeInteger(warmup) && warmup>=0)
  let before=resources()
  let peak=before.rss
  for(let i=-warmup;i<cycles;i++){
    if(i===0 && warmup){
      const warmed=resources()
      console.log('Warmup cycles',warmup,{before,warmed,peak})
      assert(warmed.fds<=before.fds+2)
      before=warmed
      peak=warmed.rss
    }
    const width=workers?8:16
    const peers=await Promise.all(Array.from({length:width},connect))
    const unexpected=[]
    for(const peer of peers) {
      peer.on('message',bytes=>unexpected.push(JSON.parse(bytes)))
      peer.send(JSON.stringify(idle))
    }
    await until(async()=> unexpected.length>0 || (await http('{active}')).data.active===width)
    assert.deepEqual(unexpected,[],`idle subscriptions at cycle ${i}: ${JSON.stringify(unexpected)}`)
    if(workerQueries) assert.equal((await parts(streamQuery))[0].errors[0].extensions.code,'OVERLOADED')
    else assert.deepEqual(await parts(streamQuery),streamed)
    for(const peer of peers)peer.terminate()
    await until(async()=> (await http('{active}')).data.active===0)
    assert.deepEqual(await parts(streamQuery),streamed)
    peak=Math.max(peak,resources().rss)
  }
  const after=resources()
  console.log('Idle subscription cycles',cycles,{before,after,peak})
  if(soakMs){
    const start=performance.now()
    let rounds=0
    while(performance.now()-start < soakMs){
      // One peer stops reading while a second client must keep making progress.
      const stalled=await connect()
      stalled.pause()
      try {
        for(let i=0;i<4;i++)stalled.send(JSON.stringify({...idle,id:String(i)}))
        await until(async()=> (await http('{active}')).data.active===4)
        for(let i=0;i<100;i++) {
          stalled.send(JSON.stringify({type:'ping',payload:{pad:'x'.repeat(2500)}}))
          if(i%10===0)assert.deepEqual(await parts(nestedQuery),nested)
        }
      } finally { stalled.terminate() }
      await until(async()=> (await http('{active}')).data.active===0)
      peak=Math.max(peak,resources().rss)
      rounds++
    }
    const final=resources()
    console.log('Slow-reader soak',{soakMs,rounds,final,peak})
    assert(final.fds<=before.fds+2)
  }
  const draining = await connect()
  draining.send(JSON.stringify(idle))
  await until(async()=> (await http('{active}')).data.active===1)
  const closed=once(draining,'close')
  await http('mutation{stop}')
  assert.equal((await closed)[0],1001)
  assert.equal((await exited)[0],0)
  // Allow the child to run shutdown and leak checks even if RSS grew.
  assert(after.fds<=before.fds+2 && peak<=before.rss+8192,JSON.stringify({before,after,peak}))
} finally {
  clearTimeout(timer)
  child.kill()
}
