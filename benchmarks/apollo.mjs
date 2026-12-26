import { ApolloServer } from '@apollo/server'
import { startStandaloneServer } from '@apollo/server/standalone'
import DataLoader from 'dataloader'
import { writeSync } from 'node:fs'
import { performance } from 'node:perf_hooks'
import { setTimeout as wait } from 'node:timers/promises'
import { graphql } from 'graphql'
import { makeExecutableSchema } from '@graphql-tools/schema'

const [port, mode, count, authors, us, output] = process.argv.slice(2)
if (!['apollo', 'apollo-loader', 'graphql-js', 'graphql-js-loader'].includes(mode)) throw Error('unknown server')
const size = Number(count)
const distinct = Number(authors)
const workMs = Number(us) / 1000
const trace = output.startsWith('trace')
const io = output.endsWith('-io')
const loaded = mode.endsWith('-loader')
const lookup = id => ({ name: `Name ${id}` })
const pool = output === 'postgres' ? new (await import('pg')).Pool({
  host: '127.0.0.1', port: Number(process.env.BENCH_PORT), user: 'reader',
  database: 'postgres', password: process.env.BENCH_SECRET, ssl: false,
  max: Number(process.env.BENCH_POOL),
}) : null

function read(keys) {
  if (trace) writeSync(1, `${keys}\n`)
  if (io) return wait(workMs)
  if (workMs > 0) {
    const start = performance.now()
    while (performance.now() - start < workMs) {}
  }
}

async function batch(keys) {
  if (pool) {
    const { rows } = await pool.query({
      name: 'batch', text: 'SELECT id, name FROM authors WHERE id = ANY($1::text[])', values: [keys],
    })
    const byId = new Map(rows.map(row => [row.id, row]))
    return keys.map(id => byId.get(id))
  }
  const pending = read(keys.length)
  if (pending) await pending
  return keys.map(lookup)
}

const schema = makeExecutableSchema({
  typeDefs: `
    type Query { hello: String!, posts(cursor: String): [Post!]! }
    type Post { title: String!, author: Author! }
    type Author { name: String! }
  `,
  resolvers: {
    Query: {
      hello() {
        if (trace) writeSync(1, '0\n')
        return 'Hello, world!'
      },
      posts(_parent, { cursor }) {
        if (pool && cursor != null) return pool.query({
          name: 'page', text: "SELECT title, author_id FROM posts WHERE cohort = split_part($1, ':', 1) AND position >= split_part($1, ':', 2)::int ORDER BY position LIMIT 100",
          values: [cursor],
        }).then(result => result.rows)
        if (pool) return pool.query({
          name: 'posts', text: 'SELECT title, author_id FROM posts WHERE cohort = $1 ORDER BY position LIMIT 100',
          values: [String(distinct)],
        }).then(result => result.rows)
        if (trace) writeSync(1, '0\n')
        const result = []
        for (let i = 0; i < size; i++) {
          result.push({ title: `Post ${i}`, author_id: `user-${i % distinct}` })
        }
        return result
      },
    },
    Post: {
      author: loaded
        ? (post, _args, ctx) => ctx.authors.load(post.author_id)
        : post => {
            if (pool) return pool.query({
              name: 'author', text: 'SELECT id, name FROM authors WHERE id = $1', values: [post.author_id],
            }).then(result => result.rows[0])
            const pending = read(1)
            if (pending) return pending.then(() => lookup(post.author_id))
            return lookup(post.author_id)
          },
    },
  },
})

const context = () => loaded ? { authors: new DataLoader(batch) } : {}
const server = new ApolloServer({ schema })
if (port === 'engine') {
  const [source, ...counts] = process.argv.slice(8)
  const core = mode.startsWith('graphql-js')
  if (!core) await server.start()
  async function execute() {
    const contextValue = context()
    if (core) return JSON.stringify(await graphql({ schema, source, contextValue }))
    const { body } = await server.executeOperation({ query: source }, { contextValue })
    if (body.kind !== 'single') throw Error('unexpected incremental result')
    return JSON.stringify(body.singleResult)
  }
  const expected = await execute()
  for (const n of counts.map(Number)) {
    const start = process.hrtime.bigint()
    for (let i = 0; i < n; i++) {
      if (await execute() !== expected) throw Error('response changed')
    }
    console.log(String(process.hrtime.bigint() - start))
  }
  console.log(expected)
  if (!core) await server.stop()
  if (pool) await pool.end()
} else {
  await startStandaloneServer(server, {
    listen: { port: Number(port), host: '127.0.0.1' },
    context: async () => context(),
  })
}
