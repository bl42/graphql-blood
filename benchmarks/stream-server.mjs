import {ApolloServer, HeaderMap} from '@apollo/server'
import {makeExecutableSchema} from '@graphql-tools/schema'
import {GraphQLStreamDirective, GraphQLSchema, parse, validate, subscribe} from 'graphql'
import {createServer} from 'node:http'
import {once} from 'node:events'

const config = makeExecutableSchema({
  typeDefs:'type Query { nums:[Int!]! } type Subscription { count:Int! }',
  resolvers:{Query:{nums:()=>[1,2,3]},Subscription:{count:{async *subscribe(){
    for(let count=1;count<=Number(process.env.EVENTS||2);count++) yield {count}
  }}}}
}).toConfig()
const schema=new GraphQLSchema({...config,directives:[...config.directives,GraphQLStreamDirective]})
const server=new ApolloServer({schema,stopOnTerminationSignals:false})
await server.start()
createServer(async (req,res)=>{
  if(req.headers.authorization!=='Bearer test') return res.writeHead(403).end()
  let raw=''
  for await(const chunk of req) raw+=chunk
  const body=JSON.parse(raw)
  if(req.headers.accept==='text/event-stream'){
    // Apollo Server has no built-in SSE subscription transport.
    const document=parse(body.query)
    if(validate(schema,document).length) return res.writeHead(400).end()
    const events=await subscribe({schema,document})
    res.writeHead(200,{'content-type':'text/event-stream'})
    for await(const event of events) {
      if(!res.write(`event: next\ndata: ${JSON.stringify(event)}\n\n`)) await once(res,'drain')
    }
    return res.end('event: complete\ndata:\n\n')
  }
  const reply=await server.executeHTTPGraphQLRequest({httpGraphQLRequest:{
    method:'POST',headers:new HeaderMap(Object.entries(req.headers)),search:'',body
  },context:async()=>({})})
  res.writeHead(reply.status??200,Object.fromEntries(reply.headers))
  if(reply.body.kind==='complete') return res.end(reply.body.string)
  for await(const chunk of reply.body.asyncIterator) if(!res.write(chunk)) await once(res,'drain')
  res.end()
}).listen(Number(process.argv[2]),'127.0.0.1')
