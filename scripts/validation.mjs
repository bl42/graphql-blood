// Compare complete documents, not isolated rule results. No upstream source is vendored.
import { readFileSync, readdirSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { buildSchema, validate, parse, print, assertValidSchema, graphqlSync, buildClientSchema, getIntrospectionQuery, lexicographicSortSchema, printSchema } from 'graphql'
import assert from 'node:assert/strict'

const [binary, upstream, spec] = process.argv.slice(2)
const dir = `${upstream}/src/validation/__tests__`
const fixture = readFileSync(`${dir}/harness.ts`, 'utf8').match(/testSchema: GraphQLSchema = buildSchema\(`([^`]+)`\)/)[1]
const cases = new Map()
let disagreements = 0
function addQueries(sdl, documents, identity) {
  const schema = buildSchema(sdl)
  assertValidSchema(schema)
  for (const [name, text] of documents) {
    const query = text.trim()
    const key = `${sdl}\n${query}`
    if (cases.has(key)) continue
    let valid
    try { valid = validate(schema, parse(query)).length === 0 }
    catch (error) { if (!error.message.startsWith('Syntax Error:')) throw error; valid = false }
    // September 2026 §5.8.5 explicitly marks this a counter-example. GraphQL.js
    // 17.1 accepts it. Always report that disagreement and enforce the spec.
    if (name === 'Section 5' && query.startsWith('mutation addNullableCat(')) {
      assert.ok(section.includes('```graphql counter-example\n' + query))
      if (valid) { disagreements++; console.log('GraphQL.js accepted the §5.8.5 addNullableCat counter-example') }
      valid = false
    }
    cases.set(key, { schema: sdl, query, valid, name, identity })
  }
}
const documents = []
for (const name of readdirSync(dir).sort()) {
  if (!name.endsWith('Rule-test.ts')) continue
  const source = readFileSync(`${dir}/${name}`, 'utf8')
  for (const [, text] of source.matchAll(/(?:expectValid|expectErrors)\(\s*`([^`]+)`/g)) {
    if (text.includes('${') || text.includes('\\')) continue
    documents.push([name, text])
  }
}
addQueries(fixture, documents, 'GeoPoint')
if (cases.size !== 523) throw Error('Upstream document corpus changed')
const section = readFileSync(`${spec}/spec/Section 5 -- Validation.md`, 'utf8')
const blocks = Array.from(section.matchAll(/```graphql (?:counter-)?example\n([\s\S]*?)```/g), m => m[1])
const schemaText = blocks.filter((b,i) => i === 0 || /^(extend type Query|type Arguments|interface Node) /.test(b)).join('\n')
const specDocs = []
for (const block of blocks) {
  if (!/^(query|mutation|subscription|fragment|\{)/.test(block)) continue
  specDocs.push(['Section 5', block])
  // Turn isolated fragment examples into reachable selections too.
  const match = /^fragment (\w+) on (\w+)/.exec(block)
  if (match) {
    const field = { Dog:'dog', Pet:'pet', Human:'human', CatOrDog:'catOrDog', Arguments:'arguments' }[match[2]]
    if (field) specDocs.push(['Section 5 (spread)', `{${field}{...${match[1]}}}\n${block}`])
  }
}
addQueries(schemaText, specDocs)
const rows = Array.from(cases.values())
const schemas = new Set()
for (const path of ['type/__tests__/validation-test.ts','utilities/__tests__/buildASTSchema-test.ts','utilities/__tests__/buildClientSchema-test.ts']) {
  const source = readFileSync(`${upstream}/src/${path}`, 'utf8')
  for (const [, sdl] of source.matchAll(/buildSchema\(\s*`([^`]+)`/g)) {
    if (!sdl.includes('${') && !sdl.includes('\\')) schemas.add(sdl.trim())
  }
}
for (const sdl of schemas) {
  let valid = true
  try { assertValidSchema(buildSchema(sdl)) } catch { valid = false }
  rows.push({schema:sdl, valid, name:'SDL', identity:/\bscalar Custom\b/.test(sdl) ? 'Custom' : undefined})
}
function run(rows) {
  const input = rows.map(row => JSON.stringify(row)).join('\n') + '\n'
  const results = execFileSync(binary, { input, encoding:'utf8', maxBuffer:16 << 20 }).trim().split('\n').map(line => JSON.parse(line))
  if (results.length !== rows.length) throw Error(`Expected ${rows.length} responses, received ${results.length}`)
  return results
}
const results = run(rows)
let mismatches = 0
for (const [i, row] of rows.entries()) {
  if (row.query && typeof results[i] === 'string') throw Error(`Native fixture schema: ${results[i]}`)
  if (row.valid === (results[i] === true)) continue
  console.error(row.name, (row.query ?? row.schema).replace(/\s+/g,' '), results[i] === true ? 'unexpected acceptance' : results[i].errors?.[0].message ?? results[i])
  mismatches++
}
console.log(`${cases.size} executable documents and ${schemas.size} schemas (${rows.filter(r => r.valid).length} valid), ${mismatches} unexpected mismatches, ${disagreements} spec/reference disagreements`)

const operations = []
const argumentSchema = `input Filter { required:Int! = 2 tags:[String!]! = ["a"] }
  enum Color { RED BLUE }
  input Choice @oneOf { x:Int label:String }
  type Query { value(x:Int! = 1, f:Filter, choice:Choice, color:Color, list:[Int!]):String other:String }`
for (const [arg, types] of [
  ['x', ['Int', 'Int!', 'Int=2', 'Int=null', 'Float', '[Int]']],
  ['f', ['Filter','Filter!', 'Filter={}', 'Filter={tags:["b"]}']],
  ['choice', ['Choice', 'Choice!', 'Choice={label:"x"}']],
  ['color', ['Color', 'Color!', 'Color=RED', 'String']],
  ['list', ['[Int]', '[Int!]', '[Int!]!', 'Int!', '[[Int!]!]']],
]) {
  for (const type of types) for (const v of [undefined,null,0,2.25,true,'RED','invalid',[],[null],[1],{}, {required:null}, {tags:'x'}, {x:1}, {label:null}, {label:'a',x:2}]) {
    operations.push({schema:argumentSchema,execute:`query Q($v:${type}){value(${arg}:$v) other}`,variables:{v},root:{value:'ok',other:'ok'}})
  }
}
for (const [type,expression] of [['Int','list:[$v]'],['Int=1','list:[$v]'],['Int','f:{required:$v}'],['String','f:{tags:[$v]}'],['String!','f:{tags:[$v]}']]) {
  for (const v of [undefined,null,1,'x']) operations.push({schema:argumentSchema,execute:`query Q($v:${type}){value(${expression}) other}`,variables:{v},root:{other:'ok'}})
}
const outputs = [null, true, false, 0, -1, 1, 2.5, 2147483647, 2147483648, '2', '0.0', ' -5 ', 'true', '', ' ', 'RED', [], {}, [1], [1, null], [null, 2], [['3']]]
for (const scalar of ['Int','Float','String','Boolean','ID','Color']) {
  for (const type of [scalar, `${scalar}!`, `[${scalar}]`, `[${scalar}!]!`, `[[${scalar}!]]`]) {
    const schema = `enum Color {RED BLUE} type Query {value:${type} other:String}`
    for (const value of outputs) operations.push({schema, execute:'{alias:value other}', root:{value,other:'ok'}})
  }
}
const abstract = `interface Node {id:ID!} type A implements Node {id:ID! name:String}
  type B implements Node {id:ID! value:Int} union Item=A|B type Query {nodes:[Node] items:[Item]!}`
const objects = [{__typename:'A',id:1,name:'a'}, {__typename:'B',id:2,value:4}, {__typename:'C'}, {}, null]
for (const a of objects) for (const b of objects) {
  operations.push({schema:abstract, root:{nodes:[a,b],items:[b,a]},
    execute:'{nodes{__typename id ... on A{name}} items{... on A{name} ... on B{value}}}'})
}
const actual = run(operations)
const compiled = new Map()
function normalize(r) {
  // Section 7 requires at least one request error; implementations may fail
  // fast. Execution results must agree on every path and on response order.
  if (!('data' in r)) {
    assert.ok(r.errors?.length && r.errors.every(e => typeof e.message === 'string' && !e.path))
    return { rejected:true }
  }
  return {data:JSON.stringify(r.data), paths:r.errors?.map(e=>e.path) ?? []}
}
for (const [i,row] of operations.entries()) {
  if (!compiled.has(row.schema)) compiled.set(row.schema,buildSchema(row.schema))
  const rootValue = row.variables ? {...row.root,value:args=>JSON.stringify(args)} : row.root
  const expected = graphqlSync({schema:compiled.get(row.schema), source:row.execute, rootValue, variableValues:JSON.parse(JSON.stringify(row.variables ?? {}))})
  try {
    const reference = JSON.parse(JSON.stringify(expected))
    // Argument maps are unordered. Preserve field order in the response itself.
    if (row.variables && typeof reference.data?.value === 'string') {
      assert.deepStrictEqual(JSON.parse(actual[i].data.value), JSON.parse(reference.data.value))
      reference.data.value = actual[i].data.value
    }
    assert.deepStrictEqual(normalize(actual[i]), normalize(reference))
  }
  catch {
    if (mismatches < 12) console.error(row.variables ? [row.execute,row.variables] : [row.schema,row.root], normalize(actual[i]), normalize(expected))
    mismatches++
  }
}
console.log(`${operations.length} execution cases; ${mismatches} total unexpected mismatches`)
const introspection = getIntrospectionQuery({typeDepth:12, inputValueDeprecation:true, directiveIsRepeatable:true, schemaDescription:true, specifiedByUrl:true, oneOf:true})
const checks = [...new Set([fixture, schemaText, abstract, argumentSchema, ...rows.filter(r => !r.query && r.valid).map(r => r.schema)])]
const responses = run(checks.map(schema => ({schema, execute:introspection, identity:/\bscalar Custom\b/.test(schema) ? 'Custom' : undefined})))
for (const [i,sdl] of checks.entries()) {
  try {
    if (responses[i].errors) throw Error(JSON.stringify(responses[i].errors))
    const client = buildClientSchema(responses[i].data)
    assertValidSchema(client)
    const print = schema => printSchema(lexicographicSortSchema(schema))
    assert.equal(print(client), print(buildSchema(sdl)))
  } catch (e) {
    if (mismatches < 12) console.error('Introspection', sdl.slice(0,100), e.message.slice(0,900))
    mismatches++
  }
}
console.log(`${checks.length} introspection round trips; ${mismatches} total unexpected mismatches`)
// Inspect the wire values directly: buildClientSchema supplies its own built-ins.
const appendix = readFileSync(`${spec}/spec/Appendix D -- Specified Definitions.md`, 'utf8')
const definitions = parse(appendix.split('```graphql\n')[1].split('```')[0]).definitions
const meta = run([{schema:'type Query{ f(x:Int,id:ID):Float }',execute:introspection}])[0].data.__schema
function typeRef(t) {
  if (t.kind === 'LIST') return `[${typeRef(t.ofType)}]`
  if (t.kind === 'NON_NULL') return `${typeRef(t.ofType)}!`
  return t.name
}
function names(list) { return list.map(n=>n.name.value).sort() }
function checkArgs(actual, expected = []) {
  assert.deepEqual(actual.map(a=>a.name).sort(),names(expected))
  for (const a of expected) {
    const arg = actual.find(x=>x.name===a.name.value)
    assert.equal(typeRef(arg.type),print(a.type))
    assert.equal(arg.defaultValue,a.defaultValue ? print(a.defaultValue) : null)
  }
}
for (const def of definitions) {
  const name = def.name.value
  if (def.kind === 'DirectiveDefinition') {
    const d = meta.directives.find(d=>d.name===name)
    assert.equal(d.isRepeatable,def.repeatable)
    assert.deepEqual([...d.locations].sort(),def.locations.map(l=>l.value).sort())
    checkArgs(d.args,def.arguments)
    continue
  }
  const t = meta.types.find(t=>t.name===name)
  assert.equal(t.kind,def.kind.replace('TypeDefinition','').toUpperCase())
  if (def.values) assert.deepEqual(t.enumValues.map(v=>v.name).sort(),names(def.values))
  if (def.fields) {
    assert.deepEqual(t.fields.map(f=>f.name).sort(),names(def.fields))
    for (const field of def.fields) {
      const f = t.fields.find(f=>f.name===field.name.value)
      assert.equal(typeRef(f.type),print(field.type))
      checkArgs(f.args,field.arguments)
    }
  }
}
assert.equal(definitions.length,18)
console.log(`${definitions.length} Appendix D definitions matched native introspection`)
if (mismatches) process.exitCode = 1
