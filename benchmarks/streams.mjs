// Linux loopback; include subscription setup, both events and completion.
import assert from 'node:assert/strict'
import http from 'node:http'
import {spawn} from 'node:child_process'
import {once} from 'node:events'
import {readFileSync} from 'node:fs'
import {setTimeout as wait} from 'node:timers/promises'
import {fileURLToPath} from 'node:url'

const [blood, rust, node = fileURLToPath(new URL('stream-server.mjs', import.meta.url))] = process.argv.slice(2)
const port = Number(process.env.PORT || 4519)
const trials = Number(process.env.TRIALS || 2000)
const clients = Number(process.env.CLIENTS || 4)
const rounds = Number(process.env.ROUNDS || 3)
assert([clients, trials, rounds].every(n => Number.isSafeInteger(n) && n > 0))
assert(trials % clients === 0)
const servers = {
  blood: [blood, port],
  'async-graphql': [rust, port, 'async-graphql'],
  juniper: [rust, port, 'juniper'],
  apollo: [process.execPath, node, port]
}
function check(body, mime, multipart) {
  if (!multipart) {
    assert.match(mime, /^text\/event-stream/)
    const frames = body.trim().split(/\r?\n\r?\n/)
    assert.equal(frames.length, 3)
    for (let i = 0; i < 2; i++) {
      assert.match(frames[i], /^event: next\r?\n/)
      assert.deepEqual(JSON.parse(frames[i].split('data:')[1]), {data:{n:i+1}})
    }
    assert.match(frames[2], /^event: complete\r?\ndata:$/)
    return
  }
  assert.match(mime, /^multipart\/mixed/)
  const boundary = /boundary="?([^"; ]+)/.exec(mime)[1]
  const parts = body.trim().split(`--${boundary}`)
  assert.equal(parts.shift(), '')
  assert.equal(parts.pop(), '--')
  const patches = parts.map(p => JSON.parse(p.trim().split('\r\n\r\n')[1]))
  assert.deepEqual(patches[0].data, {nums:[1]})
  assert.equal(patches[0].hasNext, true)
  assert.deepEqual(patches[0].pending, [{id:'0',path:['nums']}])
  assert.deepEqual(patches.flatMap(p => p.incremental ?? []).flatMap(p => {
    assert.equal(p.id,'0')
    assert.equal(p.errors,undefined)
    return p.items
  }), [2,3])
  assert.deepEqual(patches.flatMap(p => p.completed ?? []), [{id:'0'}])
  assert.equal(patches.at(-1).hasNext,false)
  for(const p of patches) assert.equal(p.errors,undefined)
}
async function run(name, round, multipart) {
  const [cmd,...args] = servers[name]
  const child = spawn(cmd,args,{stdio:['ignore','inherit','inherit']})
  const exit = once(child,'exit')
  const agent = new http.Agent({keepAlive:true,maxSockets:clients})
  const headers = {'content-type':'application/json',authorization:'Bearer test',
    accept:multipart?'multipart/mixed; incrementalSpec=v0.2, application/json':'text/event-stream'}
  const data = JSON.stringify({query:multipart?'{nums @stream(initialCount:1)}':'subscription{n:count}'})
  async function request() {
    const start = performance.now()
    const req = http.request({host:'127.0.0.1',port,agent,path:'/graphql',method:'POST',headers})
    req.setTimeout(5000,()=>req.destroy(new Error('timeout')))
    req.end(data)
    const [res] = await once(req,'response')
    let body = ''
    for await (const chunk of res) body += chunk
    const elapsed = performance.now()-start
    assert.equal(res.statusCode,200,body)
    check(body,res.headers['content-type'],multipart)
    return elapsed
  }
  try {
    for(let i=0;;i++) {
      try { await request(); break }
      catch(e) { if(i>150 || e.code!=='ECONNREFUSED' || child.exitCode!==null) throw e; await wait(20) }
    }
    async function sample(n) {
      const times = []
      await Promise.all(Array.from({length:clients},async()=>{
        for(let i=0;i<n;i++) times.push(await request())
      }))
      return times
    }
    await sample(100)
    const start=performance.now()
    const times=await sample(trials/clients)
    const rate=trials*1000/(performance.now()-start)
    times.sort((a,b)=>a-b)
    const rss=readFileSync(`/proc/${child.pid}/status`,'utf8').match(/VmHWM:\s+(\d+)/)[1]
    console.log([multipart?'multipart':'sse',name==='apollo'&&!multipart?'graphql-js':name,round,
      clients,trials,rate.toFixed(2),...[.5,.95,.99].map(p=>times[Math.ceil(p*trials)-1].toFixed(4)),rss].join(','))
  } finally {
    agent.destroy()
    child.kill()
    await exit
  }
}
console.log('transport,server,round,clients,operations,ops_s,p50_ms,p95_ms,p99_ms,peak_kib')
for(let round=1;round<=rounds;round++){
  for(const multipart of [false,true]){
    const names=multipart?['blood','apollo']:Object.keys(servers)
    for(let i=0;i<names.length;i++) await run(names[(i+round-1)%names.length],round,multipart)
  }
}
