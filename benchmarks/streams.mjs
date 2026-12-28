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
const events = Number(process.env.EVENTS || 2)
const shards = Number(process.env.SHARDS || 1)
const cpus = process.env.SERVER_CPUS
const fresh = process.env.FRESH === '1'
assert([clients, trials, rounds,shards].every(n => Number.isSafeInteger(n) && n > 0))
assert([2,4096].includes(events))
assert(trials % clients === 0)
const servers = {
  blood: [blood, port, events===2?'reactor':'series', shards],
  'async-graphql': [rust, port, 'async-graphql', events],
  juniper: [rust, port, 'juniper', events],
  apollo: [process.execPath, node, port]
}
const baseline=process.env.BASELINE
if(baseline) {
  assert(cpus,'Set SERVER_CPUS for comparisons with BASELINE')
  servers.baseline=[baseline,port]
  if(shards>1) servers.single=[blood,port,events===2?'reactor':'series',1]
}
function check(body, mime, multipart) {
  if (!multipart) {
    assert.match(mime, /^text\/event-stream/)
    const frames = body.trim().split(/\r?\n\r?\n/)
    assert.equal(frames.length, events+1)
    for (let i = 0; i < events; i++) {
      assert.match(frames[i], /^event: next\r?\n/)
      assert.deepEqual(JSON.parse(frames[i].split('data:')[1]), {data:{n:i+1}})
    }
    assert.match(frames[events], /^event: complete\r?\ndata:$/)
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
  const [cmd,...args] = cpus ? ['taskset','-c',cpus,...servers[name]] : servers[name]
  const child = spawn(cmd,args,{stdio:['ignore','inherit','inherit']})
  const exit = once(child,'exit')
  const agent = new http.Agent({keepAlive:!fresh,maxSockets:clients})
  const headers = {'content-type':'application/json',authorization:'Bearer test',
    accept:multipart?'multipart/mixed; incrementalSpec=v0.2, application/json':'text/event-stream'}
  if(fresh) headers.connection='close'
  const data = JSON.stringify({query:multipart?'{nums @stream(initialCount:1)}':'subscription{n:count}'})
  let reused=0
  async function request() {
    const start = performance.now()
    const req = http.request({host:'127.0.0.1',port,agent,path:'/graphql',method:'POST',headers})
    req.setTimeout(5000,()=>req.destroy(new Error('timeout')))
    req.end(data)
    const [res] = await once(req,'response')
    if(fresh) assert(!req.reusedSocket)
    if(req.reusedSocket) reused++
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
    await sample(events===2?100:2)
    reused=0
    const start=performance.now()
    const times=await sample(trials/clients)
    const rate=trials*1000/(performance.now()-start)
    times.sort((a,b)=>a-b)
    const rss=readFileSync(`/proc/${child.pid}/status`,'utf8').match(/VmHWM:\s+(\d+)/)[1]
    console.log([...(baseline?[cpus.replaceAll(',','+'),fresh?'fresh':'default',events,reused]:[]),
      multipart?'multipart':'sse',name==='apollo'&&!multipart?'graphql-js':name,round,
      clients,trials,rate.toFixed(2),...[.5,.95,.99].map(p=>times[Math.ceil(p*trials)-1].toFixed(4)),rss].join(','))
  } finally {
    agent.destroy()
    child.kill()
    await exit
  }
}
console.log((baseline?'cpus,connections,events,reused,':'')+'transport,server,round,clients,operations,ops_s,p50_ms,p95_ms,p99_ms,peak_kib')
for(let round=1;round<=rounds;round++){
  for(const multipart of events>2||process.env.SSE_ONLY||baseline?[false]:[false,true]){
    const names=(multipart?['blood','apollo']:Object.keys(servers)).filter(n=>!process.env.SERVERS||process.env.SERVERS.split(',').includes(n))
    assert(names.length)
    for(let i=0;i<names.length;i++) await run(names[(i+round-1)%names.length],round,multipart)
  }
}
