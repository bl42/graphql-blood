// Compare complete documents, not isolated rule results. No upstream source is vendored.
import { readFileSync, readdirSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { buildSchema, validate, parse, print, assertValidSchema, graphqlSync, buildClientSchema, getIntrospectionQuery, lexicographicSortSchema, printSchema } from 'graphql'
import assert from 'node:assert/strict'
import { executeSync, subscribe } from 'graphql'

const [binary, upstream, spec] = process.argv.slice(2)
const appendix = readFileSync(`${spec}/spec/Appendix D -- Specified Definitions.md`, 'utf8')
const definitions = parse(appendix.split('```graphql\n')[1].split('```')[0]).definitions
const locations = definitions.find(d=>d.name.value==='__DirectiveLocation').values.map(v=>v.name.value)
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
const mergeSchema = `
  interface Named {name:String child:Named}
  interface Tagged {tag:String child:Named}
  type A implements Named {name:String child:A n:Int}
  type B implements Named & Tagged {name:String tag:String child:B n:Int}
  type C implements Tagged {tag:String child:B n:Int}
  union Item = A | B | C
  type Query {items:[Item!]!}`
const selections = []
for (const [on,fields] of Object.entries({
  A:['name','n','child{name}','child{x:name}'],
  B:['name','tag','n','child{x:tag}','child{x:name}'],
  C:['tag','n','child{x:tag}','child{x:name}'],
  Named:['name','child{x:name}','child{... on B{x:tag}}'],
  Tagged:['tag','child{x:name}','child{... on B{x:tag}}']
})) for (const field of fields) selections.push(`... on ${on}{key:${field}}`)
const merges = []
for (const a of selections) for (const b of selections) merges.push(['abstract field merging',`{items{${a} ${b}}}`])
addQueries(mergeSchema,merges)
const narrow = mergeSchema.replace('items:[Item!]!', 'items:[Item!]! a:A')
const nested = []
for (const x of ['name','tag','n','child{x:name}','child{x:tag}']) {
  for (const y of ['name','tag','n','child{x:name}','child{x:tag}']) {
    const left = `... on B{key:${x}}`
    const right = `... on B @skip(if:true){key:${y}}`
    nested.push(['unreachable siblings',`{a{... on Named{${left} ${right}}}}`],
      ['unreachable merged parents',`{a{... on Named{${left}}} a{... on Named{${right}}}}`],
      ['unreachable named spreads',`{a{... on Named{...F ...G}}} fragment F on B{key:${x}} fragment G on B{key:${y}}`])
  }
}
addQueries(narrow,nested)
const rows = Array.from(cases.values())
const schemas = new Set()
for (const path of readdirSync(`${upstream}/src`, {recursive:true}).sort()) {
  if (!path.endsWith('-test.ts')) continue
  const source = readFileSync(`${upstream}/src/${path}`, 'utf8')
  for (const [, sdl] of source.matchAll(/buildSchema\(\s*`([^`]+)`/g)) {
    if (!sdl.includes('${') && !sdl.includes('\\')) schemas.add(sdl.trim())
  }
}
assert.equal(schemas.size,306)
// Vary the wrapper and inherited contract independently. Also exercise
// forward extensions of interfaces that have no concrete type at declaration.
for (const child of ['Root','Child','Leaf','Leaf!','[Leaf]','[Leaf!]!']) {
  for (const required of ['Root','Root!','[Root]','[Root!]!']) {
    for (const inherited of ['Root & Child','Child']) {
      schemas.add(`schema {query:Read} type Read {node:Root}
        extend interface Child {next:${child}}
        interface Root {next:${required}}
        interface Child implements Root {id:ID!}
        type Leaf implements ${inherited} {id:ID! next:${child}}`)
    }
  }
}
for (const edge of ['Choice','Choice!','[Choice!]!']) {
  for (const escape of ['','n:Int','more:[Choice!]']) {
    schemas.add(`type Query {find(filter:Choice):Int}
      input Choice @oneOf {node:Node ${escape}}
      input Node {link:${edge}}`)
  }
}
assert.equal(schemas.size,363)
for (const sdl of schemas) {
  let valid = true
  try { assertValidSchema(buildSchema(sdl)) } catch { valid = false }
  if (valid && sdl.includes('on FRAGMENT_VARIABLE_DEFINITION')) {
    assert.ok(!locations.includes('FRAGMENT_VARIABLE_DEFINITION'))
    disagreements++
    console.log('GraphQL.js accepts experimental FRAGMENT_VARIABLE_DEFINITION outside Appendix D')
    valid = false
  }
  rows.push({schema:sdl, valid, name:'SDL', identity:/\bscalar Custom\b/.test(sdl) ? 'Custom' : undefined})
}
function run(rows) {
  const input = rows.map(row => JSON.stringify(row)).join('\n') + '\n'
  const results = execFileSync(binary, { input, encoding:'utf8', maxBuffer:64 << 20 }).trim().split('\n').map(line => JSON.parse(line))
  if (results.length !== rows.length) throw Error(`Expected ${rows.length} responses, received ${results.length}`)
  return results
}
const results = run(rows)
let mismatches = 0
for (const [i, row] of rows.entries()) {
  if (row.query && typeof results[i] === 'string') throw Error(`Native fixture schema: ${results[i]}`)
  if (row.query && results[i] !== true) {
    assert.ok(results[i].errors?.length && !('data' in results[i]))
    for (const error of results[i].errors) {
      assert.ok(error.locations?.length && error.locations.every(p=>p.line>0 && p.column>0), JSON.stringify({row:row.query,error}))
    }
  }
  if (row.valid === (results[i] === true)) continue
  console.error(row.name, (row.query ?? row.schema).replace(/\s+/g,' '), results[i] === true ? 'unexpected acceptance' : results[i].errors?.[0].message ?? results[i])
  mismatches++
}
const diagnostics = [
  '{\n  unknown\n  missing\n  a { nope }\n}',
  '{ a { name(bad:1) tag } }',
  '{ a { name @invalid } other }',
  '{ a { x:name x:n } }',
  '{ a { ... on Named { ... on B { x:name } ... on B { x:tag } } } }',
  '{ a { ...F ...F } } fragment F on A { bad missing }',
  '{ a { name } }\nfragment Unused on A { name }',
  'query One { missing } query Two { other }',
  'query X{a{n}} query X{a{name}}',
  '{...F} fragment F on Query{a{n}} fragment F on Query{a{name}}',
  'query Q($x:Boolean!,$x:Boolean!){a @skip(if:$x){n}}',
  'query Q($x:String){a @skip(if:$x){n}}',
  '{a @skip(if:1){n}}',
  '{a @skip(if:true) @skip(if:true){n}}',
  '{a @skip(if:true,if:true){n}}',
]
const diagnosticSchema = buildSchema(narrow)
const nativeDiagnostics = run(diagnostics.map(query=>({schema:narrow,query})))
for (const [i,query] of diagnostics.entries()) {
  const expected = validate(diagnosticSchema,parse(query))
  assert.ok(expected.length)
  const positions = errors => errors.map(e=>e.locations.map(p=>`${p.line}:${p.column}`).sort().join(',')).sort()
  assert.deepEqual(positions(nativeDiagnostics[i].errors),positions(expected),query)
}
console.log(`${diagnostics.length} validation error sets matched including all source positions`)
console.log(`${cases.size} executable documents and ${schemas.size} schemas (${rows.filter(r => r.valid).length} valid), ${mismatches} unexpected mismatches, ${disagreements} spec/reference disagreements`)

const operations = []
// Decode only literal fixture strings. Never import or execute upstream tests.
function decodeFixture(s) {
  return s.replace(/\\(u\{[0-9a-fA-F]+\}|u[\da-fA-F]{4}|x[\da-fA-F]{2}|.)/g, (_,seq)=>{
    if (seq.startsWith('u{')) return String.fromCodePoint(parseInt(seq.slice(2,-1),16))
    if (seq.length>1) return String.fromCharCode(parseInt(seq.slice(1),16))
    return ({n:'\n',r:'\r',b:'\b',f:'\f',t:'\t',v:'\v','0':'\0'})[seq] ?? seq
  })
}
const lexer = readFileSync(`${upstream}/src/language/__tests__/lexer-test.ts`,'utf8')
const tokens = new Set()
for (const [,literal] of lexer.matchAll(/(?:lexOne|expectSyntaxError)\(\s*'((?:\\.|[^'\\])*)'\s*,?\)/g)) {
  const token = decodeFixture(literal)
  if (/^["\d.+-]/.test(token) && token.isWellFormed()) tokens.add(token)
}
for (const token of tokens) {
  const schema = `type Query {value(x:${token.startsWith('"')?'String':'Float'}):String}`
  operations.push({schema,execute:`{value(x:${token})}`,variables:{}})
}
assert.equal(tokens.size,94)
console.log(`${tokens.size} upstream lexer fixtures exercised as argument literals`)
for (const row of cases.values()) {
  if (row.schema !== mergeSchema || !row.valid) continue
  const items = ['A','B','C'].map(__typename=>({__typename,name:'parent',tag:'label',n:3,child:{name:'child',tag:'nested'}}))
  operations.push({schema:mergeSchema,execute:row.query,root:{items}})
}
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
for (const [type,expression] of [['Int=1','choice:{x:$v}'],['Int','list:[$v]'],['Int=1','list:[$v]'],['Int','f:{required:$v}'],['String','f:{tags:[$v]}'],['String!','f:{tags:[$v]}']]) {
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
  const args = {schema:compiled.get(row.schema), source:row.execute, rootValue, variableValues:JSON.parse(JSON.stringify(row.variables ?? {}))}
  let expected = graphqlSync(args)
  if (row.execute === String.raw`{value(x:"too long \u{000000000} esc")}`) {
    assert.match(expected.errors[0].message,/Invalid Unicode escape sequence/)
    disagreements++
    console.log('GraphQL.js limits braced escapes to eight digits; §2 uses HexDigit+ with a scalar range check')
    expected = graphqlSync({...args,source:String.raw`{value(x:"too long \u{0} esc")}`})
  }
  if (row.execute === '{value(x:-1.123e4567)}') {
    assert.equal(graphqlSync({...args,rootValue:{value:args=>String(args.x)}}).data.value,'-Infinity')
    disagreements++
    console.log('GraphQL.js passed -Infinity to the resolver; §3.5.2 requires a request error')
    assert.deepEqual(normalize(actual[i]),{rejected:true})
    continue
  }
  // §5.8.5 IsVariableUsageAllowed permits a non-null variable default. The
  // reference validator handles Choice and Choice! inconsistently. Check its
  // exact rejection, then compare the independently executed operation.
  if (row.execute === 'query Q($v:Int=1){value(choice:{x:$v}) other}') {
    assert.deepEqual(expected.errors?.map(e=>e.message),[
      'Variable "$v" is of type "Int" but must be non-nullable to be used for OneOf Input Object "Choice".'
    ])
    if (row.variables.v === undefined) {
      disagreements++
      console.log('GraphQL.js rejects a defaulted OneOf variable allowed by §5.8.5; comparing execution separately')
    }
    expected = executeSync({...args,document:parse(row.execute)})
  }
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
{
  const schema = `interface Node { id: ID! }
    interface Content implements Node { id: ID! title: String! }
    type Post implements Node & Content { id: ID! title: String! }
    type Author implements Node { id: ID! name: String! }
    type Query { nodes: [Node!]! }`
  const reference = buildSchema(schema)
  const root = {nodes: [{__typename:'Post', id:'1', title:'Ink'}, {__typename:'Author', id:'2', name:'Ada'}]}
  const query = '{nodes{__typename id ... on Content{title} ... on Author{name}}}'
  const [sdl, types, typed, manual] = run([
    {directory:true}, {directory:true, execute:introspection}, {directory:true, execute:query},
    {schema, root, execute:query}
  ])
  const canonical = s => printSchema(lexicographicSortSchema(s))
  assert.equal(canonical(buildSchema(sdl)), canonical(reference))
  assert.equal(canonical(buildClientSchema(types.data)), canonical(reference))
  assert.deepEqual(typed, manual)
  assert.deepEqual(typed, JSON.parse(JSON.stringify(graphqlSync({schema:reference, source:query, rootValue:root}))))
  console.log('Typed interface inheritance: SDL, introspection and execution matched GraphQL.js and manual execution')
}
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
const printed = run(checks.map(schema=>({schema,print:true,identity:/\bscalar Custom\b/.test(schema) ? 'Custom' : undefined})))
for (const [i,sdl] of checks.entries()) {
  const canonical = text => printSchema(lexicographicSortSchema(buildSchema(text)))
  assert.equal(canonical(printed[i]),canonical(sdl))
}
console.log(`${checks.length} native SDL round trips matched canonical reference schemas`)
const subSDL = `type Query {ok:Boolean} type Subscription {post(id:ID!):Post! posts:[Post!]} type Post {id:ID! title:String}`
const subSchema = buildSchema(subSDL)
const post = {id:1,title:'new'}
const events = [post,null,{},post].map(p=>({post:p,posts:[post,p]}))
const streams = []
for (const source of [
  `subscription($id:ID!){p:post(id:$id){id title}}`,
  `subscription($id:ID!){post(id:$id){id} post(id:$id){title}}`,
  `subscription($id:ID!){...F} fragment F on Subscription {post(id:$id){id}}`,
  `subscription {posts { id title @skip(if:true) }}`,
  `subscription {a:posts {id} b:posts {id}}`,
  `subscription {__typename}`,
  `subscription {post {id}}`,
]) for (const id of [null,2]) streams.push({schema:subSDL,subscribe:source,events,variables:{id}})
const nativeStreams = run(streams)
for (const [i,row] of streams.entries()) {
  const document = parse(row.subscribe)
  const errors = validate(subSchema,document)
  const source = async function* () { yield* events }
  const reference = errors.length ? {errors} : await subscribe({schema:subSchema,document,variableValues:row.variables,rootValue:{post:source,posts:source}})
  if (Symbol.asyncIterator in reference) {
    const results = []
    for await (const r of reference) results.push(normalize(r))
    assert.deepEqual(nativeStreams[i].map(normalize),results)
  } else assert.deepEqual(normalize(nativeStreams[i]),normalize(reference))
}
console.log(`${streams.length} subscription requests matched including per-event data and error paths`)
console.log(`${disagreements} documented specification/reference differences; ${mismatches} unexpected mismatches`)
assert.equal(disagreements,5)
if (mismatches) process.exitCode = 1
