#!/usr/bin/env bash
# Exercise the documented API across a package boundary, including the deriver.
set -euo pipefail
root=$(git rev-parse --show-toplevel)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
cat > package.blood <<EOF
Package {
    name: "consumer"
    entry: "consumer.main"
    deps: [
        Dep { name: "graphql", source: .Git { url: "file://$root", rev: "$(git -C "$root" rev-parse HEAD)" }, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
    ]
    grants: [
        Grant { via: ["graphql", "http"], caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
        Grant { via: ["graphql", "http", "schedule"], caps: [.Clock] }
        Grant { via: ["graphql", "http", "tls"], caps: [.Fs] }
        Grant { via: ["graphql", "http", "tls.io"], caps: [.Fs, .Net] }
    ]
}
EOF
sed -n '/^namespace consumer$/,/^```$/p' "$root/README.md" | sed '/^```$/d' > main.blood
blood pkg lock
blood check
result=$(blood run)
echo "$result"
test "$result" = '{"data":{"hello":"Hello, Blood!"}}'

# Add HTTP directly for the scoped README example.
sed -i '/^    deps: \[$/a\        Dep { name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }' package.blood
sed -i '/^    grants: \[$/a\        Grant { via: ["http", "schedule"], caps: [.Clock] }\n        Grant { via: ["http", "tls"], caps: [.Fs] }\n        Grant { via: ["http", "tls.io"], caps: [.Fs, .Net] }' package.blood
blood pkg lock
sed -n '/^### Request-scoped HTTP/,/^### Manual schemas/p' "$root/README.md" |
    sed -n '/^```blood$/,/^```$/p' | sed '/^```/d' >> main.blood
cp "$root/scripts/consumer-tests.txt" consumer_tests.blood
blood test
rm consumer_tests.blood

# Refuse malformed declarations at the derive boundary, before serving.
reject() {
    local declaration=$1 reason=$2
    cat > main.blood <<EOF
namespace consumer
pub struct PrivateError {}
@derive(graphql.Api)
pub service Example {
    @graphql.query
    fn ping() -> bool
    $declaration
}
pub fn main() fails { graphql.CoercionError } { let _ = Example.schema()? }
EOF
    if blood check >diagnostic 2>&1; then
        echo "Accepted invalid declaration: $declaration" >&2
        exit 1
    fi
    grep -F "$reason" diagnostic || { cat diagnostic >&2; exit 1; }
}
reject $'@graphql.query\n    fn count() -> u64' 'count: Use str, bool, i32, f64'
reject $'@graphql.query\n    fn x(id: Option<Option<str>>) -> str' 'x.id: Nested Option'
reject $'@graphql.query\n    fn data() -> str fails { PrivateError }' 'PrivateError'
reject $'@graphql.mutation(typo: true)\n    fn save() -> bool' 'Mutation takes no arguments'
reject $'@graphql.query\n    @graphql.mutation\n    fn save() -> bool' 'Choose either query or mutation'
