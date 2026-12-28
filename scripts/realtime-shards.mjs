// Linux: verify independent listeners on the same port and cross-lane delivery.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { readFileSync, readdirSync } from 'node:fs'
import { request } from 'node:http'
import { setTimeout as wait } from 'node:timers/promises'

const port = Number(process.env.PORT || 4489)
const shards = Number(process.env.SHARDS || 4)
const soakMs = Number(process.env.SOAK_MS || 0)
const warmupMs = Number(process.env.WARMUP_MS || 0)
assert(Number.isSafeInteger(soakMs) && soakMs>=0)
assert(Number.isSafeInteger(warmupMs) && warmupMs>=0)
const child = spawn(process.argv[2],[port,'reactor',shards],{stdio:'inherit'})
const exited = once(child,'exit')
const timer = setTimeout(()=>child.kill(),20000+warmupMs+soakMs)
const post = (query, accept='application/json', authorization='Bearer test') =>
  fetch(`http://127.0.0.1:${port}/graphql`,{method:'POST',headers:{
    'content-type':'application/json',accept,authorization,connection:'close'
  },body:JSON.stringify({query}),signal:AbortSignal.timeout(5000)})
const json = async query => (await post(query)).json()
const counts = async () => (await json('{active readers}')).data
const resources = () => ({
  fds:readdirSync(`/proc/${child.pid}/fd`).length,
  rssKiB:Number(readFileSync(`/proc/${child.pid}/status`,'utf8').match(/VmRSS:\s+(\d+)/)[1])
})
async function until(check) {
  const end = performance.now()+3000
  while(!await check()) {
    assert(performance.now()<end,'server did not recover within three seconds')
    await wait(10)
  }
}
const liveQuery = '{live @stream(initialCount:1)}'
async function openLive() {
  // fetch replaces cancelled sockets with idle connections, skewing fd counts.
  const req = request({host:'127.0.0.1',port,path:'/graphql',method:'POST',agent:false,
    headers:{'content-type':'application/json',accept:'text/event-stream',authorization:'Bearer test'},
    signal:AbortSignal.timeout(5000)})
  const response = once(req,'response')
  req.end(JSON.stringify({query:liveQuery}))
  const [reply] = await response
  assert.equal(reply.statusCode,200)
  const reader = reply.setEncoding('utf8')[Symbol.asyncIterator]()
  let text = ''
  while(!text.includes('\n\n')) {
    const chunk = await reader.next()
    assert(!chunk.done)
    text += chunk.value
  }
  assert.match(text,/"live":\[1\]/)
  return {reader,text}
}
async function publish(readers) {
  assert.deepEqual(await json('mutation{publish}'),{data:{publish:true}})
  await Promise.all(readers.map(async({reader,text})=>{
    for await(const chunk of reader) text += chunk
    const frames = text.trim().split('\n\n')
    assert.equal(frames.length,4)
    assert.match(frames[1],/"items":\[2\]/)
    assert.match(frames[2],/"hasNext":false/)
    assert.equal(frames[3],'event: complete\ndata:')
  }))
}
const openMany = length => Promise.all(Array.from({length},openLive))
async function saturate(idleFds) {
  // The example shares 64 publisher slots across listeners.
  const readers = await openMany(64)
  const overflow = await post(liveQuery,'text/event-stream')
  const text = await overflow.text()
  assert.match(text,/"code":"OVERLOADED"/)
  assert.doesNotMatch(text,/"live":\[1\]/)
  assert.deepEqual(await json('{online readers}'),{data:{online:true,readers:64}})
  await Promise.all(readers.splice(32).map(({reader})=>reader.return()))
  // Refill before publishing: draining the old set would mask leaked slots.
  // Closing a socket can precede the cancellation callback on its listener.
  await until(async()=>(await counts()).readers===32)
  await publish([...readers,...await openMany(32)])
  assert.deepEqual(await json('mutation{publish}'),{data:{publish:false}})
  assert.deepEqual(await counts(),{active:0,readers:0})
  await until(()=>resources().fds<=idleFds)
}
async function runRounds(idleFds, duration) {
  const start = performance.now()
  let rounds = 0
  do {
    await saturate(idleFds)
    rounds++
  } while(performance.now()-start<duration)
  return {rounds,ms:Math.round(performance.now()-start),...resources(),...await counts()}
}
try {
  const listeners = () => readFileSync('/proc/net/tcp','utf8').trim().split('\n')
    .map(line=>line.trim().split(/\s+/))
    .filter(row=>row[3]==='0A' && row[1]===`0100007F:${port.toString(16).toUpperCase().padStart(4,'0')}`).length
  for(let i=0;i<100 && listeners()!==shards && child.exitCode===null;i++) await wait(20)
  assert.equal(listeners(),shards)
  const denied = await post('subscription{count}','text/event-stream','Bearer denied')
  assert.equal(denied.status,403)
  await denied.text()
  await publish(await openMany(24))
  if(shards>=4) {
    const idleFds = resources().fds
    const warmup = await runRounds(idleFds,warmupMs)
    const measured = await runRounds(idleFds,soakMs)
    console.log('Saturation and recovery',{warmup,measured})
  }
  const live = await openMany(8)
  const pending = Promise.allSettled(Array.from({length:16},async()=>{
    const response = await post('subscription{idle}','text/event-stream')
    assert.equal(response.status,200)
    return response.text()
  }))
  await until(async()=>(await counts()).active===16)
  assert.deepEqual(await counts(),{active:16,readers:8})
  // The 300 ms query should finish within the host's 500 ms drain window.
  const slow = post('{slow}','text/event-stream').then(r=>r.text())
  await until(async()=>(await counts()).active===17)
  const shutdown = performance.now()
  assert.deepEqual(await json('mutation{stop}'),{data:{stop:true}})
  assert.equal(await slow,'event: next\ndata: {"data":{"slow":true}}\n\nevent: complete\ndata:\n\n')
  assert.deepEqual(await exited,[0,null])
  for(const result of await pending) {
    if(result.status==='rejected') throw result.reason
    assert.equal(result.value,'event: complete\ndata:\n\n')
  }
  for(const {reader} of live) {
    let text = ''
    for await(const chunk of reader) text += chunk
    assert.match(text,/"code":"SHUTTING_DOWN"/)
    assert.match(text,/"hasNext":false}\n\nevent: complete\ndata:\n\n$/)
    assert.doesNotMatch(text,/"items"/)
  }
  assert(performance.now()-shutdown<3000,'shutdown took over three seconds')
  assert.equal(listeners(),0)
  console.log(`${shards} listeners: shutdown with 16 idle subscriptions, 8 live lists and 1 finite query in ${Math.round(performance.now()-shutdown)} ms`)
} finally {
  clearTimeout(timer)
  child.kill()
}
