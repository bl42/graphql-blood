import assert from 'node:assert/strict'
import {spawn} from 'node:child_process'
import {setTimeout as wait} from 'node:timers/promises'
import {ApolloGateway,IntrospectAndCompose} from '@apollo/gateway'
import {ApolloServer} from '@apollo/server'

const base = Number(process.env.PORT || 4327)
const subgraphs = ['catalog','shipping'].map((name,i)=>({name,url:`http://127.0.0.1:${base+i}/graphql`}))
const children = subgraphs.map(({name},i)=>spawn(process.argv[2],[String(base+i),name,process.argv[3] || 'sdl'],{stdio:'inherit'}))
const gateway = new ApolloGateway({supergraphSdl:new IntrospectAndCompose({subgraphs})})
const server = new ApolloServer({gateway,apollo:{key:undefined,graphRef:undefined}})
const post = async (url,query,variables={}) => {
  const r = await fetch(url,{method:'POST',headers:{'content-type':'application/json'},
    body:JSON.stringify({query,variables}),signal:AbortSignal.timeout(5000)})
  const value = await r.json()
  assert.equal(r.status,200,JSON.stringify(value))
  assert(!value.errors,JSON.stringify(value))
  return value.data
}
const trials=Number(process.env.TRIALS || 100)
const started=performance.now()
let running=false
try {
  for (const {url} of subgraphs) {
    let sdl
    for(let i=0;i<100;i++){
      try {sdl=(await post(url,'{_service{sdl}}'))._service.sdl;break}
      catch(e){if(e.name!=='TypeError')throw e;await wait(20)}
    }
    assert(sdl?.includes('@key') && sdl.includes('@link') && !sdl.includes('_entities'))
    if(url===subgraphs[0].url) {
      assert(sdl.includes('@cost('))
      assert(sdl.includes(process.argv[3]==='typed'?'@tag(':'@listSize('))
    }
  }
  await server.start()
  running=true
  console.log('Native startup and gateway composition ms',Math.round(performance.now()-started))
  const query='{products{id name shippingCost}}'
  const expected=[{id:'1',name:'Cue',shippingCost:15},{id:'2',name:'Chalk',shippingCost:5}]
  expected.push(expected[0])
  async function throughGateway(){
    const result=await server.executeOperation({query})
    assert.equal(result.body.kind,'single')
    const value=JSON.parse(JSON.stringify(result.body.singleResult))
    assert.deepEqual(value,{data:{products:expected}})
  }
  await throughGateway()
  const references=['2','1','2','missing'].map(id=>({id,__typename:'Product'}))
  assert.deepEqual(await post(subgraphs[0].url,
    'query Refs($r:[_Any!]!){_entities(representations:$r){... on Product{name}}}',{r:references}),
    {_entities:[{name:'Chalk'},{name:'Cue'},{name:'Chalk'},null]})
  const t0=performance.now()
  for(let i=0;i<trials;i++)await throughGateway()
  console.log('Checked cross-subgraph operations/s',Math.round(trials*1000/(performance.now()-t0)))
  const reps=Array.from({length:100},(_,i)=>({__typename:'Product',id:String(i%2+1),weight:i%2?1:3}))
  const result={_entities:reps.map(({weight})=>({shippingCost:weight*5}))}
  const t1=performance.now()
  for(let i=0;i<trials;i++){
    assert.deepEqual(await post(subgraphs[1].url,
      'query Refs($r:[_Any!]!){_entities(representations:$r){... on Product{shippingCost}}}',{r:reps}),result)
  }
  console.log('Checked direct entities/s',Math.round(trials*100000/(performance.now()-t1)))
} finally {
  for (const child of children)child.kill()
  if(running)await server.stop()
}
