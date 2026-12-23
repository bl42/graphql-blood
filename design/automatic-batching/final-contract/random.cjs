const {buildSchema,graphql,GraphQLError,version,defaultFieldResolver,locatedError,responsePathAsArray}=require("graphql")
const {readFileSync,writeFileSync}=require("node:fs")
const assert=require("node:assert/strict")
assert.equal(version,"17.1.0")
const schema=buildSchema(`
type Query { posts:[Post]!, strict:[Post!]!, user(id:Int!):User }
type Mutation { rename(label:String!):Post! }
type Post { title:String!, author:User!, reviewer:User, comments(limit:Int):[Comment!]! }
type Comment { body:String!, author:User! }
type User { name:String! }
`)
function app(i,trace) {
  let account=`customer-${i}-with-a-distinct-heap-backed-account`
  const error=(message,code)=>{throw new GraphQLError(message,{extensions:{code}})}
  const denied=()=>error("Forbidden","FORBIDDEN")
  function byID(id) {
    trace.pol++
    if (id===8) denied()
    if (id===9) error("User not found","NOT_FOUND")
    if (id>=10 && id<=12) error("Unable to read users","INTERNAL_SERVER_ERROR")
    return {name:`${account}:${id}`}
  }
  const post=(id,title=`Post ${id}`)=>({
    title, async author(){trace.g++;if (id===3) denied();return byID(id)},
    reviewer(){if(id>2)return null;trace.old++;return {name:`old-${account}:${id}`}},
    comments({limit}) {
      const rows=id>2?[]:[{body:'one',author:()=>byID(id)}]
      if(rows.length && (limit??2)>1) rows.push({body:'two',author:()=>byID(4)})
      return rows
    },
  })
  return {
    user:({id})=>byID(id),
    posts:()=>[1,2,null,1,3,8,9].map(id=>id===null?null:post(id)),
    strict:()=>[8,4,9,9].map(id=>post(id)),
    rename:({label})=>{
      const before=byID(1)
      account=label
      trace.writes.push(`write:${label}`)
      if(label==="stop") denied()
      return post(1,before.name+"->"+byID(1).name)
    },
  }
}
let state=32311731
function next(n) {
  state=(Math.imul(1664525,state)+1013904223)>>>0
  return Math.floor(n*(state/4294967296))
}
const choose=a=>a[next(a.length)]
const repeat=(n,fn)=>Array.from({length:n},(_,i)=>fn(i)).join(" ")
const directive=()=>choose(["","",""," @include(if:true)"," @skip(if:false)"," @skip(if:true)"," @include(if:false)"])
const people=()=>choose(["{name}","{who:name name}","{name __typename}","{__typename name}","{... on User{name}}","{name name}"])
const author=()=>`author${directive()}${people()}`
function comments() {
  const limit=choose(["","(limit:0)","(limit:1)","(limit:2)","(limit:null)"])
  return `comments${limit}${directive()}{body a:${author()} b:${author()}}`
}
function fields() {
  return repeat(1+next(6),j=>{
    const field=choose(["review","title","type","author","author","comments","comments"])
    return `f${j}:`+({
      review:()=>`reviewer${directive()}${people()}`,
      title:()=>"title"+directive(),
      type:()=>"__typename"+directive(),author,comments,
    })[field]()
  })
}
function query(i) {
  if(i%13===0) return `mutation Update${i}{${repeat(1+next(4),n=>{
    const label=next(7)===0?"stop":`rev-${i}-${n}`
    return `r${n}:rename(label:"${label}")${directive()}{${fields()}}`
  })}}`
  if(i%11===0) return `query Nested${i}{l:posts{...S${i}} m:posts{...S${i}}} fragment S${i} on Post{${fields()}}`
  if(i%7===0) return `query Variable${i}($id:Int!=${next(14)},$yes:Boolean!=${next(2)===0}){a:user(id:$id){name} b:user(id:$id) @include(if:$yes){name} p:posts { ${fields()} }}`
  if(i%5===0) return `query List${i}{strict{title ${author()}}}`
  return `query Q${i}{${repeat(1+next(6),j=>{
    const field=next(10)<6?`user(id:${next(15)})${directive()}${people()}`:`posts${directive()}{${fields()}}`
    return `a${j}:${field}`
  })}}`
}
function stableErrors(errors=[]) {
  return errors.map(e=>JSON.stringify([e.path,e.message,e.locations,e.extensions.code])).sort()
}
const readLines=p=>readFileSync(p,"utf8").trimEnd().split("\n")
async function generate(n) {
  const queries=Array.from({length:n},(_,i)=>query(i))
  const expected=[],raised=[]
  for(const [i,source] of queries.entries()) {
    const trace={g:0,pol:0,old:0,writes:[],errors:[]}
    // GraphQL.js suppresses later rejected siblings at an already nulled
    // ancestor. Also collect the exact errors actually raised by the app
    // before its executor chooses which positions to cancel.
    function fieldResolver(obj,args,ctx,info) {
      function remember(e) {
        trace.errors.push(locatedError(e,info.fieldNodes,responsePathAsArray(info.path)))
        throw e
      }
      try {
        const v=defaultFieldResolver(obj,args,ctx,info)
        return v instanceof Promise?v.catch(remember):v
      } catch(e) {return remember(e)}
    }
    const r=await graphql({schema,source,rootValue:app(i,trace),fieldResolver})
    if(!('data' in r)) throw Error(source+"\n"+JSON.stringify(r))
    trace.writes=trace.writes.join(",")
    raised.push(JSON.stringify(trace))
    expected.push(JSON.stringify(r))
  }
  writeFileSync("queries.txt",queries.join("\n")+"\n")
  writeFileSync("oracle.ndjson",expected.join("\n")+"\n")
  writeFileSync("raised.ndjson",raised.join("\n")+"\n")
  console.log(`Generated ${new Set(queries).size} unique documents, GraphQL.js ${version}`)
}
function parse(p,n) {
  const rows=readLines(p).map((line,i)=>{
    const [id,thread,start,stop,status,g,pol,old,writes,groups,body]=line.split("\t")
    assert.equal(i,+id)
    return {i,thread,start:+start,stop:+stop,status:+status,g:+g,pol:+pol,old:+old,writes,groups:groups?groups.split("|"):[],body:JSON.parse(body)}
  })
  assert.equal(rows.length,n)
  const times=rows.flatMap(r=>[[r.start,1],[r.stop,-1]]).sort((a,b)=>a[0]-b[0]||a[1]-b[1])
  let max=0,active=0
  for (const [,step] of times) {active+=step;max=Math.max(max,active)}
  const groupCount=rows.reduce((n,r)=>n+r.groups.length,0)
  console.log(`${p}: cases=${n} threads=${new Set(rows.map(r=>r.thread)).size} peak=${max} fetches=${groupCount} guards=${rows.reduce((n,r)=>r.g+n,0)} policies=${rows.reduce((n,r)=>r.pol+r.old+n,0)}`)
  return rows
}
function compare(paths) {
  const queries=readLines("queries.txt")
  const oracle=readLines("oracle.ndjson").map(JSON.parse)
  const raised=readLines("raised.ndjson").map(JSON.parse)
  assert.equal(queries.length,oracle.length)
  assert.equal(queries.length,raised.length)
  let base,problems=0
  const issue=(i,kind,a,b)=>{
    if(++problems<=4) console.error(JSON.stringify({i,kind,query:queries[i],a,b}).slice(0,2500))
  }
  for (const path of paths) {
    const rows=parse(path,queries.length)
    let exact=0,additional=0
    for(const r of rows) {
      const expected=oracle[r.i]
      const trace=raised[r.i]
      if(r.status!==200 || JSON.stringify(r.body.data)!==JSON.stringify(expected.data)) issue(r.i,"data",r.body,expected)
      const got=stableErrors(r.body.errors),want=stableErrors(expected.errors)
      if(JSON.stringify(got)===JSON.stringify(want)) exact++
      else {
        if(want.some(e=>!got.includes(e))) issue(r.i,"missing reference errors",got,want)
        additional+=got.length-want.length
        for(const e of r.body.errors||[]) {
          if(want.includes(stableErrors([e])[0]))continue
          const [key,index]=e.path
          const sameAncestor=expected.errors?.some(f=>f.path[0]===key &&
            (f.path[1]===index && expected.data?.[key]?.[index]===null || key==="strict" && expected.data===null))
          if(!sameAncestor)issue(r.i,"unexpected extra error",e,expected.errors)
        }
      }
      const observed=stableErrors(trace.errors)
      if(JSON.stringify(got)!==JSON.stringify(observed))issue(r.i,"raised by resolvers",got,observed)
      const unique=new Set((r.body.errors||[]).map(e=>JSON.stringify(e.path)))
      if(unique.size!==got.length)issue(r.i,"duplicate error paths",got,want)
      if(trace.g!==r.g || trace.pol!==r.pol || trace.old!==r.old || trace.writes!==r.writes)issue(r.i,"JS effects",r,trace)
      if(base) {
        const b=base[r.i]
        if(b.g!==r.g || b.pol!==r.pol || b.old!==r.old || b.writes!==r.writes || JSON.stringify(b.body)!==JSON.stringify(r.body)) issue(r.i,"native mismatch",r,b)
        if(r.groups.length>b.groups.length) issue(r.i,"extra requests",r.groups,b.groups)
      }
      if(!queries[r.i].startsWith("mutation") && path.includes("grouped")) {
        const sent=new Set()
        for(const line of r.groups) {
          const [source,account,keys]=line.split(":")
          assert.equal(account,`customer-${r.i}-with-a-distinct-heap-backed-account`)
          for (const key of keys.split(",")) {
            const name=`${source}:${key}`
            if(sent.has(name) || key==="8") issue(r.i,"duplicate or forbidden key",name,r.groups)
            sent.add(name)
          }
        }
      }
    }
    console.log(`GraphQL.js exact error sets=${exact}/${rows.length}; additional raised sibling errors=${additional} in ${rows.length-exact} documents`)
    base??=rows
  }
  console.log(`unexplained differences=${problems}`)
  process.exitCode=problems?1:0
}
if(process.argv[2]==="make") generate(+process.argv[3]||1024)
else compare(process.argv.slice(2))
