// Run against the configured example with GRAPHQL_BATCH_MAX=10.
import assert from 'node:assert/strict'
import { ApolloClient, InMemoryCache, gql } from '@apollo/client/core'
import { BatchHttpLink } from '@apollo/client/link/batch-http'

const sizes = []
const link = new BatchHttpLink({
  uri: 'http://127.0.0.1:4001/graphql',
  batchMax: 10,
  fetch(url, options) {
    sizes.push(JSON.parse(options.body).length)
    return fetch(url, options)
  },
})
const client = new ApolloClient({ link, cache: new InMemoryCache() })
const query = gql`query Greeting($name: String!) { hello(name: $name) }`
const greet = name => client.query({ query, variables: { name }, fetchPolicy: 'no-cache' })
try {
  const replies = await Promise.all([greet('Ada'), greet('Lin')])
  assert.deepEqual(replies.map(reply => reply.data.hello), ['Hello, Ada!', 'Hello, Lin!'])
  const mixed = await Promise.allSettled([
    greet('Grace'), client.query({ query: gql`query Invalid { unknown }` }), greet('Sam'),
  ])
  assert.equal(mixed[0].value.data.hello, 'Hello, Grace!')
  assert.equal(mixed[1].status, 'rejected')
  assert.equal(mixed[1].reason.errors[0].extensions.code, 'GRAPHQL_VALIDATION_FAILED')
  assert.equal(mixed[2].value.data.hello, 'Hello, Sam!')
  assert.deepEqual(sizes, [2, 3])
  console.log('Apollo BatchHttpLink: ordered variables and mixed validation results passed')
} finally {
  client.stop()
}
