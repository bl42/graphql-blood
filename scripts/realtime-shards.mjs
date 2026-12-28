// Linux: verify independent listeners on the same port and cross-lane delivery.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { readFileSync } from 'node:fs'
import { setTimeout as wait } from 'node:timers/promises'

const port = Number(process.env.PORT || 4489)
const shards = Number(process.env.SHARDS || 4)
const child = spawn(process.argv[2],[port,'reactor',shards],{stdio:'inherit'})
const exited = once(child,'exit')
const timer = setTimeout(()=>child.kill(),20000)
const post = (query, accept='application/json', authorization='Bearer test') =>
  fetch(`http://127.0.0.1:${port}/graphql`,{method:'POST',headers:{
    'content-type':'application/json',accept,authorization,connection:'close'
  },body:JSON.stringify({query}),signal:AbortSignal.timeout(5000)})
try {
  const listeners = () => readFileSync('/proc/net/tcp','utf8').trim().split('\n')
    .map(line=>line.trim().split(/\s+/))
    .filter(row=>row[3]==='0A' && row[1]===`0100007F:${port.toString(16).toUpperCase().padStart(4,'0')}`).length
  for(let i=0;i<100 && listeners()!==shards && child.exitCode===null;i++) await wait(20)
  assert.equal(listeners(),shards)
  assert.equal((await post('subscription{count}','text/event-stream','Bearer denied')).status,403)
  const readers = await Promise.all(Array.from({length:24},async()=>{
    const reply = await post('{live @stream(initialCount:1)}','text/event-stream')
    assert.equal(reply.status,200)
    const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader()
    let text = ''
    while(!text.includes('\n\n')) {
      const chunk = await reader.read()
      assert(!chunk.done)
      text += chunk.value
    }
    assert.match(text,/"live":\[1\]/)
    return {reader,text}
  }))
  assert.deepEqual(await (await post('mutation{publish}')).json(),{data:{publish:true}})
  await Promise.all(readers.map(async({reader,text})=>{
    for(;;){
      const chunk = await reader.read()
      if(chunk.done) break
      text += chunk.value
    }
    const frames = text.trim().split('\n\n')
    assert.equal(frames.length,4)
    assert.match(frames[1],/"items":\[2\]/)
    assert.match(frames[2],/"hasNext":false/)
    assert.equal(frames[3],'event: complete\ndata:')
  }))
  assert.deepEqual(await (await post('mutation{stop}')).json(),{data:{stop:true}})
  assert.deepEqual(await exited,[0,null])
  assert.equal(listeners(),0)
  console.log(`${shards} listeners: authentication, 24 delayed SSE streams, publication and shutdown passed`)
} finally {
  clearTimeout(timer)
  child.kill()
}
