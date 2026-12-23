import { ApolloServer } from '@apollo/server'
import { startStandaloneServer } from '@apollo/server/standalone'
import DataLoader from 'dataloader'
import { writeSync } from 'node:fs'
import { performance } from 'node:perf_hooks'

const [port, mode, count, authors, us, output] = process.argv.slice(2)
if (!['apollo', 'apollo-loader'].includes(mode)) throw Error('unknown server')
const size = Number(count)
const distinct = Number(authors)
const workMs = Number(us) / 1000
const trace = output === 'trace'
const loaded = mode === 'apollo-loader'
const lookup = id => ({ name: `Name ${id}` })

function read(keys) {
  if (trace) writeSync(1, `${keys}\n`)
  if (workMs > 0) {
    const start = performance.now()
    while (performance.now() - start < workMs) {}
  }
}

async function batch(keys) {
  read(keys.length)
  return keys.map(lookup)
}

const server = new ApolloServer({
  typeDefs: `
    type Query { hello: String!, posts: [Post!]! }
    type Post { title: String!, author: Author! }
    type Author { name: String! }
  `,
  resolvers: {
    Query: {
      hello() {
        if (trace) writeSync(1, '0\n')
        return 'Hello, world!'
      },
      posts() {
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
            read(1)
            return lookup(post.author_id)
          },
    },
  },
})

await startStandaloneServer(server, {
  listen: { port: Number(port), host: '127.0.0.1' },
  context: async () => loaded ? { authors: new DataLoader(batch) } : {},
})
