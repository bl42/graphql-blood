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
result=$(blood run)
echo "$result"
test "$result" = '{"data":{"hello":"Hello, Blood!"}}'
