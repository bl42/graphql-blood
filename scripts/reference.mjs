// Development only. Exercise the running greetings example over HTTP.
import assert from 'node:assert/strict'
import {
  assertValidSchema, buildClientSchema, buildSchema, getIntrospectionQuery,
  graphql, lexicographicSortSchema, printSchema,
} from 'graphql'

const schema = buildSchema(`
  type Query { hello(name: String): String! posts: [Post!]! }
  type Post { title: String! author: Author! }
  type Author { name: String! }
`)
const rootValue = {
  hello: ({ name }) => `Hello, ${name ?? 'world'}!`,
  posts: [{ title: 'First', author: { name: 'Ada' } }, { title: 'Second', author: { name: 'Lin' } }],
}
async function send(query, variables) {
  const response = await fetch('http://127.0.0.1:4000/api/graphql', {
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ query, variables }), signal: AbortSignal.timeout(5000),
  })
  return { status: response.status, body: await response.json() }
}
for (const options of [{}, {
  inputValueDeprecation: true, directiveIsRepeatable: true, schemaDescription: true,
  specifiedByUrl: true, oneOf: true,
}]) {
  const { body } = await send(getIntrospectionQuery(options))
  assert.equal(body.errors, undefined)
  const client = buildClientSchema(body.data)
  assertValidSchema(client)
  assert.equal(printSchema(lexicographicSortSchema(client)), printSchema(lexicographicSortSchema(schema)))
}

let count = 0
async function compare(source, variableValues = {}) {
  const expected = await graphql({ schema, source, rootValue, variableValues })
  const { status, body } = await send(source, variableValues)
  if (expected.errors) {
    assert.equal(status, 400, source)
    assert.ok(body.errors?.length && !('data' in body), source)
  } else {
    assert.equal(status, 200, source)
    assert.equal(JSON.stringify(body), JSON.stringify(expected), source)
  }
  count++
}
const selections = [
  '...F', '...F @skip(if:$x)', '... on Post {author{name}}', '... @include(if:$x){title}',
  'author{__typename}', 't:title', 'title', 't:author{name}',
]
for (const a of selections) for (const b of selections) for (const x of [true, false]) {
  await compare(`query Q($x:Boolean!){posts{${a} ${b} ...F @include(if:$x)} posts{...F}}
    fragment F on Post {author{who:name} title}`, { x })
}
for (const query of [
  '{}', '{posts{}}', '{posts{author{}}}', '{hello{}}', '{... on Query {}}',
  '{posts{...F}} fragment F on Post {}', '{posts{} posts{title}}',
  '{...F} fragment F on Query{...F}', '{...Missing}', '{... on Post {title}}',
  '{hello} fragment F on Query {hello}', '{...only} fragment only on Query {hello}',
  '{... {hello}}', '{hello hello(name:null)}', '{hello(name:"x") hello(name:"x")}',
  '{...F} fragment F on Query{...G} fragment G on Query{...F}',
  '{posts{...F @skip(if:true)} posts{...F}} fragment F on Post{author{name}}',
  'query($v:String){hello}', '{hello @include(if:1)}', '{hello(name:"""hello""")}',
  String.raw`{hello(name:"\u{1F3B1}")}`, '{posts{author_id}}', '{posts{title{__typename}}}',
  '{__schema{queryType{name}} __type(name:"Author"){fields{name type{kind ofType{name}}}}}',
  '{__type(name:"Query"){a:fields{type{...More}}}} fragment More on __Type {interfaces{inputFields @skip(if:true){name}}}',
  '{__type(name:"Query"){fields{type{interfaces{name}}}}}',
]) await compare(query)
for (const v of [null, true, 42, '', 'Blood', ['name'], { name: 'Ada' }]) {
  await compare('query($v:String="default"){hello(name:$v)}', { v })
}
console.log(`${count} GraphQL.js cases and two introspection round trips passed`)
