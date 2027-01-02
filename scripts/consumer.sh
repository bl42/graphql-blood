#!/usr/bin/env bash
# Exercise the documented API across a package boundary, including the deriver.
set -euo pipefail
root=$(git rev-parse --show-toplevel)
guide="$root/docs/guide.md"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
# Both members resolve from the local, committed checkout in this test.
export BLOOD_PKG_ALLOW_LOCAL=1
rev=$(git -C "$root" rev-parse HEAD)
mkdir standalone
(
    cd standalone
    cat > package.blood <<EOF
Package { name: "standalone", deps: [
    Dep { name: "dataloader", source: .Git { url: "file://$root", rev: "$rev", path: "dataloader" } }
] }
EOF
    cat > standalone_tests.blood <<'EOF'
namespace standalone
@derive(dataloader.Api)
priv service Codes {
    fn fetch(keys: Vec<str>) -> Vec<dataloader.Row<str,str>>
}

priv layer TestCodes: Codes {
    fn fetch(keys: Vec<str>) -> Vec<dataloader.Row<str,str>> {
        [dataloader.Row<str,str> {key:k.clone(),result:.Ok("code:$k")} for k in keys]
    }
}

test "generated loaders are usable without GraphQL" {
    provide { TestCodes } {
        let cache = Codes.cache()
        assert Codes.load_many(mut cache,["a","a"])? == [.Ok("code:a"),.Ok("code:a")]
    }
}

test "DataLoader works without a GraphQL dependency" {
    let cache = dataloader.Cache.new<str,str>()
    let rows = cache.load_many(["x","x"]) { keys =>
        assert keys.len() == 1
        [dataloader.Row {key:"x",result:.Ok("found")}]
    }?
    assert rows.len() == 2 && rows[0] == .Ok("found") && rows[1] == rows[0]
}

priv layer Directory.Sample: Directory {
    fn names(keys: Vec<str>) -> Vec<dataloader.Row<str,str>> {
        if keys == ["missing"] { return [] }
        assert keys == ["A","B"]
        [dataloader.Row {key:"B",result:.Err("denied")},
         dataloader.Row {key:"A",result:.Ok("Ada")}]
    }
    fn online_count() -> u64 { 7 }
}

test "a denied name preserves the other names and the independent online count" {
    provide { std.tasks.PoolTasks, Directory.Sample } {
        let (names,online) = dashboard(["A","B","A"])?
        assert names == [.Ok("Ada"),.Err("denied"),.Ok("Ada")]
        assert online == 7
    }
}

test "a missing row fails the dashboard instead of returning a partial batch" {
    provide { std.tasks.PoolTasks, Directory.Sample } {
        let result = try dashboard(["missing"])
        assert result is .Err(.Missing)
    }
}
EOF
    sed -n '/^namespace standalone$/,/^```$/p' "$root/dataloader/README.md" | sed '/^```$/d' > dashboard.blood
    blood pkg lock
    blood test --engine native --release
)
rm -r standalone
# Install the optional adapters as external packages, with the documented grants.
mkdir configured
(
    cd configured
    sed -n '/^Package {$/,/^}$/p' "$root/docs/plugins.md" |
        sed "s|https://github.com/bl42/graphql-blood.git\", branch: \"main|file://$root\", rev: \"$rev|" > package.blood
    cp "$root/examples/configured/main.blood" .
    blood pkg lock
    blood build configured.main --release -o configured-server
    python3 -B "$root/scripts/configured.py" ./configured-server
    cp "$root/scripts/disconnect-driver.txt" main.blood
    blood build configured.main --release -o disconnect-server
    python3 -B "$root/scripts/disconnect.py" ./disconnect-server
    cp "$root/scripts/worker-driver.txt" main.blood
    blood build configured.main --release -o worker-server
    python3 -B "$root/scripts/workers.py" ./worker-server
    sed 's/^namespace diagnostics$/namespace configured/' "$root/examples/diagnostics/main.blood" > main.blood
    blood build configured.main --release -o offline-diagnostics
    ./offline-diagnostics > reports.bin
    test -s reports.bin
    sed 's/^namespace subscriptions$/namespace configured/' "$root/examples/subscriptions/main.blood" > main.blood
    blood build configured.main --release -o subscriptions
    result=$(timeout 10 ./subscriptions)
    test "$result" = '{"data":{"postCreated":{"title":"First","author":"Ada"}}}
{"data":{"postCreated":{"title":"Second","author":"Ada"}}}'
    sed 's/^namespace concurrent$/namespace configured/' "$root/examples/concurrent/main.blood" > main.blood
    blood test --engine native
    sed -i 's/shareable service Dashboard/service Dashboard/' main.blood
    if blood check >diagnostic 2>&1; then
        echo "Accepted a concurrent API with an unshared service" >&2
        exit 1
    fi
    grep -F 'shareable' diagnostic || { cat diagnostic >&2; exit 1; }
)
rm -r configured
manifest() {
    {
        echo 'Package { name: "consumer"'
        echo 'entry: "consumer.main"'
        awk -v n="$1" '/^deps: / {i++; printing=i==n} /^```/ {printing=0} printing' "$guide" |
            sed "s|https://github.com/bl42/graphql-blood.git\", branch: \"main|file://$root\", rev: \"$rev|"
        echo '}'
    } > package.blood
    blood pkg lock
}
sed -n '/^namespace consumer$/,/^```$/p' "$guide" | sed '/^```$/d' > main.blood
manifest 1
blood check
result=$(blood run)
echo "$result"
test "$result" = '{"data":{"hello":"Hello, Blood!"}}'

# Compile the README routes with the guide's service and HTTP entry point.
manifest 2
mv main.blood original.txt
sed '/^pub fn main()/,$d' original.txt > main.blood
sed -n '/^@derive(http.Api)/,/^```$/p' "$root/README.md" | sed '/^```/d' >> main.blood
sed -n '/^pub fn main() needs { std.sys.Net/,/^```$/p' "$guide" | sed '/^```/d' >> main.blood
blood build consumer.main --release -o mounted-site
python3 -B "$root/scripts/scalars.py"
sed 's/^namespace realtime$/namespace consumer/' "$root/examples/realtime/main.blood" > main.blood
blood build consumer.main --release -o realtime-site
cp "$root/scripts/reactor-driver.txt" main.blood
blood build consumer.main --release -o typed-reactor
python3 -B "$root/scripts/reactor.py" ./typed-reactor
cp "$root/scripts/scoped-driver.txt" main.blood
sed -i '/"http", "tls"/d' package.blood
sed -i '/Dep { name: "http"/a\    Dep { name: "tls", source: .Blood, caps: [.Fs] }' package.blood
blood pkg lock
blood build consumer.main --release -o scoped-reactor
python3 -B "$root/scripts/scoped.py" ./scoped-reactor
python3 -B "$root/scripts/scoped.py" ./scoped-reactor prebound
python3 -B "$root/scripts/scoped.py" ./scoped-reactor tls
manifest 2
mv original.txt main.blood
sed -n '/^### Typed unions and interfaces/,/^### Nested field resolvers/p' "$guide" |
    sed -n '/^```blood$/,/^```$/p' | sed '/^```/d' >> main.blood
sed -n '/^### Request-scoped HTTP/,/^### Manual schemas/p' "$guide" |
    sed -n '/^@derive(graphql.Api)/,/^```$/p' | sed '/^```/d' >> main.blood
cp "$root/scripts/consumer-tests.txt" consumer_tests.blood
blood test
rm consumer_tests.blood

# Refuse malformed declarations at the derive boundary, before serving.
reject() {
    local declaration=$1 reason=$2
    cat > main.blood <<EOF
namespace consumer
pub struct PrivateError {}
pub struct Book { pub count: Option<Option<str>> }
@derive(graphql.Output)
pub struct Row { pub title: str, priv key: str }
pub struct Custom { pub text: str }
impl graphql.Output for Custom {
    fn project(value: Self) -> std.json.Value { .Null }
}
${3:-}
@derive(graphql.${4:-Api})
pub service Example {
    @graphql.query
    fn ping() -> bool
    $declaration
}
pub fn main() fails { graphql.SchemaError } { let _ = Example.schema()? }
EOF
    if blood check >diagnostic 2>&1; then
        echo "Accepted invalid declaration: $declaration" >&2
        exit 1
    fi
    grep -F "$reason" diagnostic || { cat diagnostic >&2; exit 1; }
}
reject $'@graphql.query\n    fn count() -> u64' 'count: Use str, bool, i32, f64'
reject $'@graphql.query\n    fn x(id: Option<Option<str>>) -> str' 'x.id: Nested Option'
reject $'@graphql.query\n    fn data() -> str fails { PrivateError }' 'no impl of `graphql.Error`'
reject $'@graphql.mutation(typo: true)\n    fn save() -> bool' 'Mutation takes no arguments'
reject $'@graphql.mutation\n    fn save() -> graphql.Stream<Row>' 'Use Stream<T> on a query or single-parent field'
reject $'@graphql.query\n    fn row() -> Row\n    @graphql.field(batch:true)\n    fn values(parents:Vec<Row>) -> Vec<Result<graphql.Stream<str>,graphql.FieldError>>' 'Use Stream<T> on a query or single-parent field' '' ReactorApi
reject $'@graphql.query\n    @graphql.mutation\n    fn save() -> bool' 'Choose either query or mutation'
reject $'@graphql.subscription\n    fn created() -> Row' 'Expected @graphql.subscription to return graphql.Stream<T>'
reject $'@graphql.subscription\n    @graphql.query\n    fn created() -> graphql.Stream<Row>' 'Choose one GraphQL field or operation marker'
reject $'@graphql.subscription(typo: true)\n    fn created() -> graphql.Stream<Row>' 'Subscription takes no arguments'
for name in schema execute subscribe; do
    reject "priv fn $name() -> bool" "collides with service operation \`Example.$name\`"
done
reject $'@graphql.query\n    fn book() -> Book' 'Book.count: Nested Option'
reject $'@graphql.key(fields:"key")\n    @graphql.reference\n    fn byKey(key:str) -> Option<Row>' 'Expected a public federation field' '' Federated
reject $'@graphql.key(fields:"title")\n    @graphql.reference\n    fn byTitle(title:i32) -> Option<Row>' 'matching typed parameters' '' Federated
reject $'@graphql.key(fields:"title")\n    @graphql.reference\n    @graphql.external(field:"missing")\n    fn byTitle(title:str) -> Option<Row>' 'Expected a public federation field' '' Federated
reject $'@graphql.key(fields:"title")\n    @graphql.reference(source:"missing")\n    fn byTitle(title:str) -> dataloader.Load<Option<Row>>' 'Missing matching reference loader source' '' Federated

root_query=$'@graphql.query\n    fn row() -> Row\n    '
reject $'@graphql.query\n    fn author() -> dataloader.Load<Row>' 'Missing loader source'
reject $'@graphql.query\n    @dataloader.using(source:"absent")\n    fn author() -> str' 'Expected a matching dataloader.Batch source'
reject $'@graphql.query\n    @dataloader.using(source:"source")\n    fn author() -> str\n    fn source(batch: dataloader.Batch<str,Row,graphql.FieldError,dataloader.Cache<Row,graphql.FieldError>>)' 'Expected a hidden fn source'
reject $'@graphql.query\n    fn author() -> graphql.Async<Row,str>' 'hidden fn finish_author'
reactor_field=$'@graphql.query\n    fn author() -> graphql.Async<Row,str>\n    fn finish_author(key:str) -> Row fails {graphql.FieldError}\n    '
reject "$reactor_field" 'Expected nonblocking fn ready_author' '' ReactorApi
reject "${reactor_field}fn ready_author(key:str) -> i32" 'Readiness must return bool' '' ReactorApi
reject "${reactor_field}fn ready_author(key:str) -> bool"$'\n    fn cancel_author(key:str) -> bool' 'Cancellation must return unit' '' ReactorApi
reactor_loader=$'@graphql.query\n    fn title() -> dataloader.Load<str>\n    fn titles(keys: Vec<str>) -> Vec<dataloader.Row<str,graphql.FieldError>>\n    '
reject "${reactor_loader}fn poll_titles(job:graphql.BatchRequest, mut cache:dataloader.Cache<str,graphql.FieldError>) -> bool" 'requires both poll_titles and cancel_titles' '' ReactorApi
reject "${reactor_loader}fn poll_titles(job:str) -> bool" 'Expected hidden poll_titles' '' ReactorApi
reject $'@graphql.query\n    fn author() -> dataloader.Load<Row>\n    fn rows(keys: str) -> Vec<dataloader.Row<Row,graphql.FieldError>>' 'Expected a hidden source'
reject $'@graphql.query\n    fn author() -> dataloader.Load<Row>\n    fn a(keys: Vec<str>) -> Vec<dataloader.Row<Row,graphql.FieldError>>\n    fn b(keys: Vec<str>) -> Vec<dataloader.Row<Row,graphql.FieldError>>' 'Ambiguous loader'
bad_field() {
    reject "${root_query}$1" "${2:-Invalid @graphql.field declaration}"
}
bad_field $'@graphql.field\n    fn missing() -> str'
bad_field $'@graphql.field\n    fn name(parent: Option<Row>) -> str'
bad_field $'@graphql.field\n    fn name(parent: Vec<Row>) -> str'
bad_field $'@graphql.field\n    fn name(parent: str) -> str'
bad_field $'@graphql.field\n    fn name(mut parent: Row) -> str'
bad_field $'@graphql.field\n    fn name(move parent: Row) -> str'
bad_field $'@graphql.field(name: "title")\n    fn name(parent: Row) -> str' 'Field collides with stored data'
bad_field $'@graphql.field\n    fn key(parent: Row) -> str' 'Field collides with stored data'
bad_field $'@graphql.field\n    fn name(parent: Row) -> str\n    @graphql.field(name: "name")\n    fn other(parent: Row) -> str' 'Duplicate computed field'
bad_field $'@graphql.field(batch: true)\n    fn names(parents: Vec<Row>) -> Vec<str>'
bad_field $'@graphql.field(batch: true)\n    fn names(parents: Vec<Row>) -> Vec<Result<str, PrivateError>> fails { graphql.FieldError }'
bad_field $'@graphql.field(name: "__name")\n    fn name(parent: Row) -> str'
bad_field $'@graphql.field(batch: false, batch: false)\n    fn name(parent: Row) -> str' 'duplicate_definition: batch'
bad_field $'@graphql.field(name: "x", name: "x")\n    fn name(parent: Row) -> str' 'duplicate_definition: name'
bad_field $'@graphql.field(bulk: true)\n    fn name(parent: Row) -> str'
bad_field $'@graphql.field\n    fn name(parent: Row) -> str fails { PrivateError }' 'no impl of `graphql.Error`'
reject $'@graphql.field\n    fn name(parent: Row) -> str' 'Unreachable field parent'
reject $'@graphql.query\n    fn custom() -> Custom\n    @graphql.field\n    fn label(parent: Custom) -> str' 'graphql.internal.Derived'

abstract=$'@graphql.query\n    fn search() -> Vec<Hit>'
reject $'@graphql.query\n    fn invalid(arg: Hit) -> str' 'GraphQL unions and interfaces are output types' '@derive(graphql.Output) pub enum Hit { A(Row) }'
reject "$abstract" 'Duplicate member Row' '@derive(graphql.Output) pub enum Hit { A(Row), B(Row) }'
reject "$abstract"$'\n    @graphql.field fn label(parent: Row) -> str' 'graphql.internal.Derived' 'pub enum Hit { A(Row) }
impl graphql.Output for Hit { fn project(value: Self) -> std.json.Value { .Null } }'
reject "$abstract" 'Union variants require one concrete object' '@derive(graphql.Output) pub enum Hit { A(str) }'
hit='@derive(graphql.Output) pub enum Hit { A(Row) }'
reject "$abstract" 'Expected a field trait' "$hit
@graphql.interface(Hit: Row)"
reject "$abstract" 'Expected a reachable payload enum' "$hit
pub trait Fields { fn title() -> str }
@graphql.interface(Typo: Fields)"
reject "$abstract" 'Empty interface' "$hit
pub trait Fields {}
@graphql.interface(Hit: Fields)"
reject "$abstract" 'Private fields cannot implement Hit.key' "$hit
pub trait Fields { fn key() -> str }
@graphql.interface(Hit: Fields)"
reject "$abstract" 'Missing interface field Hit.title' '@derive(graphql.Output) pub enum Hit { A(Row), B(Custom) }
pub trait Fields { fn title() -> str }
@graphql.interface(Hit: Fields)'
reject "$abstract" 'Incompatible Row.title' "$hit
pub trait Fields { fn title() -> i32 }
@graphql.interface(Hit: Fields)"
reject "$abstract"$'\n    @graphql.field fn price(parent:Row, units:str) -> str' 'Missing compatible Row.price(units)' "$hit
pub trait Fields { fn price(units: i32) -> str }
@graphql.interface(Hit: Fields)"
reject "$abstract"$'\n    @graphql.field fn price(parent:Row, units:i32) -> str' 'Extra required argument Row.price(units)' "$hit
pub trait Fields { fn price() -> str }
@graphql.interface(Hit: Fields)"
nested='@derive(graphql.Output) pub enum Hit { Child(Child) }
@derive(graphql.Output) pub enum Child { A(Row) }
pub trait Fields { fn title() -> str }'
reject "$abstract" 'Nested enums must both be registered interfaces' "$nested
@graphql.interface(Hit: Fields)"
reject "$abstract" 'Nested enums must both be registered interfaces' "$nested
@graphql.interface(Child: Fields)"
reject "$abstract" 'Incompatible Child.title' "$nested
pub trait Weaker { fn title() -> Option<str> }
@graphql.interface(Hit: Fields, Child: Weaker)"
reject "$abstract"$'\n    @graphql.field fn price(parent:Row) -> i32' 'graphql.internal.Derived' '
pub enum Hit { Child(Child) }
impl graphql.Output for Hit { fn project(value: Self) -> std.json.Value { .Null } }
@derive(graphql.Output) pub enum Child { A(Row) }
pub trait Fields { fn title() -> str }
@graphql.interface(Hit: Fields, Child: Fields)'
