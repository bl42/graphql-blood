// Development only. Compare the running greetings example with Apollo's
// standalone listener. Use the same HTTP client and headers for both.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { request } from 'node:http'
import { ApolloServer } from '@apollo/server'
import { startStandaloneServer } from '@apollo/server/standalone'

const batching = process.argv.includes('--batch')
const server = new ApolloServer({
  allowBatchedHttpRequests: batching,
  typeDefs: 'type Query { hello(name: String): String! }',
  resolvers: { Query: { hello: (_, { name }) => `Hello, ${name ?? 'world'}!` } },
})
const { url } = await startStandaloneServer(server, { listen: { host: '127.0.0.1', port: 0 } })
const reactor = process.argv.includes('--reactor')
const configured = batching || reactor
const blood = configured ? 'http://127.0.0.1:4001' : 'http://127.0.0.1:4000'
const json = 'application/json'
const gql = 'application/graphql-response+json'
const preflight = { 'apollo-require-preflight': 'true' }
const query = '{hello}'
const get = '/graphql?query=' + encodeURIComponent(query)
const post = (body = { query }, headers = {}) =>
  ['POST', '/graphql', { 'content-type': json, ...headers }, JSON.stringify(body)]
const read = (headers, path = get) => ['GET', path, headers]
const persisted = { version: 1, sha256Hash: createHash('sha256').update(query).digest('hex') }

async function send(base, [method, path, headers, body]) {
  if (base === blood && !configured) path = '/api' + path
  const response = await new Promise((resolve, reject) => {
    request(new URL(path, base), { method, headers, signal: AbortSignal.timeout(5000) }, resolve)
      .on('error', reject).end(body)
  })
  let text = ''
  for await (const chunk of response) text += chunk
  const media = response.headers['content-type']?.split(';')[0]
  const result = text && [json, gql].includes(media) ? JSON.parse(text) : {}
  const summary = value => ({
    data: value.data, errors: value.errors?.map(error => error.extensions?.code),
  })
  if (Array.isArray(result)) {
    return { status: response.statusCode, media, entries: result.map(summary), cache: response.headers['cache-control'] }
  }
  return { status: response.statusCode, media, ...summary(result) }
}

const cases = [
  ['default POST', post()],
  ['GraphQL response', post({ query }, { accept: gql })],
  ['wildcard', post({ query }, { accept: '*/*' })],
  ['client order', post({ query }, { accept: `${gql}, ${json}` })],
  ['multiple Accept lines', post({ query }, { accept: [`${json};q=0.3`, gql] })],
  ['specific wildcard', post({ query }, { accept: `*/*, application/*;q=0, ${gql};q=0.1` })],
  ['negotiated validation error', post({ query: '{unknown}' }, { accept: gql })],
  ['negotiated malformed envelope', post({ variables: [] }, { accept: gql })],
  ['weights', post({ query }, { accept: `${json};q=0.5, ${gql};q=1` })],
  ['excluded JSON', post({ query }, { accept: `${json};q=0, application/*` })],
  ['no acceptable type', post({ query }, { accept: 'text/plain' })],
  ['GET preflight', read(preflight)],
  ['GET operation header', read({ 'x-apollo-operation-name': 'Hello' })],
  ['GET JSON', read({ 'content-type': json })],
  ['GET JSON with charset', read({ 'content-type': 'Application/JSON; charset=utf-8' })],
  ['GET without preflight', read({})],
  ['GET wrong media', read({ ...preflight, 'content-type': 'text/plain' })],
  ['GET repeated query', read(preflight, get + '&query=x')],
  ['GET null variables', read(preflight, get + '&variables=null')],
  ['GET null extensions', read(preflight, get + '&extensions=null')],
  ['POST null variables', post({ query, variables: null })],
  ['POST invalid variables', post({ query, variables: [] })],
  ['POST invalid extensions', post({ query, extensions: false })],
  ['named query', post({ query: 'query Q($n:String){hello(name:$n)}', operationName: 'Q', variables: { n: 'Ada' } })],
  ['syntax error', post({ query: '{' })],
  ['validation error', post({ query: '{unknown}' })],
  ['variable error', post({ query: 'query($n:String!){hello(name:$n)}' })],
  ['multiple operations', post({ query: 'query A{hello} query B{hello}' })],
  [batching ? 'batched POST enabled' : 'batched POST disabled', post([{ query }])],
]
const named = { query: 'query Q($n:String!){hello(name:$n)}', operationName: 'Q' }
const valid = { ...named, variables: { n: 'Ada' } }
const invalid = { query: '{unknown}' }
const batchCases = [
  ['empty array', post([])],
  ['non-object', post([{ query }, null])],
  ['nested array', post([[{ query }]])],
  ['invalid variables envelope', post([{ query }, { query, variables: [] }])],
  ['fresh variables', post([valid, { ...named, variables: { n: 'Lin' } }])],
  ['validation first', post([invalid, valid])],
  ['validation last', post([valid, invalid])],
  ['syntax error', post([valid, { query: '{' }, valid])],
  ['missing variable', post([valid, named, valid])],
  ['negotiated array', post([valid, valid], { accept: gql })],
  ['APQ hits', post([{ extensions: { persistedQuery: persisted } }, valid])],
]
const differences = [
  ['APQ miss', post({ extensions: { persistedQuery: persisted } })],
  ['CORS preflight', ['OPTIONS', '/graphql', { origin: reactor ? 'https://example.org' : 'https://app.example', 'access-control-request-method': 'POST' }]],
]

// Test both orders: an exact exclusion takes precedence over a wildcard,
// and equal weights can leave the choice up to the client.
function* acceptCases() {
  const types = [json, gql, 'application/*', '*/*', 'text/plain']
  const weights = ['', ';q=0', ';q=0.1', ';q=0.999', ';q=1']
  for (const first of types) for (const second of types) {
    if (first === second) continue
    for (const a of weights) for (const b of weights) {
      const accept = `${first}${a}, ${second}${b}`
      yield [accept, post({ query }, { accept })]
    }
  }
}

async function compare(group, inputs) {
  let failures = 0
  let count = 0
  for (const [label, input] of inputs) {
    count++
    const [actual, expected] = await Promise.all([send(blood, input), send(url, input)])
    try {
      assert.deepEqual(actual, expected)
    } catch {
      failures++
      console.error(label, JSON.stringify({ blood: actual, apollo: expected }))
    }
  }
  console.log(`${count - failures}/${count} matching ${group} cases (status, media type, data and error codes)`)
  if (failures) process.exitCode = 1
}

try {
  await compare('HTTP', cases)
  await compare('Accept', acceptCases())
  if (configured) {
    await compare('configured listener', [
      ...differences,
      ['APQ registration', post({ query, extensions: { persistedQuery: persisted } })],
      ['APQ hit', post({ extensions: { persistedQuery: persisted } })],
    ])
    if (batching) await compare('batched POST', batchCases)
  } else {
    for (const [label, input] of differences) {
      console.log(label, JSON.stringify({ blood: await send(blood, input), apollo: await send(url, input) }))
    }
  }
} finally {
  await server.stop()
}
