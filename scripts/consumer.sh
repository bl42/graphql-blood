#!/usr/bin/env bash
# Exercise the documented API across a package boundary, including the deriver.
set -euo pipefail
root=$(git rev-parse --show-toplevel)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
manifest() {
    local rev
    rev=$(git -C "$root" rev-parse HEAD)
    {
        echo 'Package { name: "consumer"'
        echo 'entry: "consumer.main"'
        awk -v n="$1" '/^deps: / {i++; printing=i==n} /^```/ {printing=0} printing' "$root/README.md" |
            sed "s|https://github.com/bl42/graphql-blood.git\", branch: \"main|file://$root\", rev: \"$rev|"
        echo '}'
    } > package.blood
    blood pkg lock
}
sed -n '/^namespace consumer$/,/^```$/p' "$root/README.md" | sed '/^```$/d' > main.blood
manifest 1
blood check
result=$(blood run)
echo "$result"
test "$result" = '{"data":{"hello":"Hello, Blood!"}}'

# Add HTTP directly for the scoped README example.
manifest 2
sed -n '/^### Request-scoped HTTP/,/^### Manual schemas/p' "$root/README.md" |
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
@derive(graphql.Api)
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
reject $'@graphql.query\n    @graphql.mutation\n    fn save() -> bool' 'Choose either query or mutation'
for name in schema execute serve; do
    reject "priv fn $name() -> bool" "$name: Reserved"
done
reject $'@graphql.query\n    fn book() -> Book' 'Book.count: Nested Option'

root_query=$'@graphql.query\n    fn row() -> Row\n    '
reject $'@graphql.query\n    fn author() -> graphql.Load<Row>' 'Missing @graphql.loader'
reject $'@graphql.loader\n    fn rows(keys: Vec<str>) -> Vec<Row>' 'Expected a private loader operation'
reject $'@graphql.loader\n    fn a(keys: Vec<str>) -> Vec<graphql.Loaded<Row>>\n    @graphql.loader\n    fn b(keys: Vec<str>) -> Vec<graphql.Loaded<Row>>' 'Duplicate loader'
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
