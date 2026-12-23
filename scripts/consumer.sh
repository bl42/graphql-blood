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

# Refuse malformed declarations at the derive boundary, before serving.
reject() {
    local declaration=$1 reason=$2
    cat > main.blood <<EOF
namespace consumer
pub struct PrivateError {}
@derive(graphql.Api)
pub service Example {
    fn ping() -> bool
    $declaration
}
pub fn main() { let _ = Example.schema() }
EOF
    if blood check >diagnostic 2>&1; then
        echo "Accepted invalid declaration: $declaration" >&2
        exit 1
    fi
    grep -F "$reason" diagnostic || { cat diagnostic >&2; exit 1; }
}
reject 'fn count() -> u64' 'Use str, bool, i32, f64'
reject 'fn x(id: Option<Option<str>>) -> str' 'Nested Option'
reject 'fn data() -> str fails { PrivateError }' 'Map errors to graphql.FieldError'
reject $'@graphql.mutation(typo: true)\n    fn save() -> bool' 'mutation takes no arguments'
