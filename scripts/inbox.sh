#!/usr/bin/env bash
# Compile against the committed public packages, outside their workspace.
set -euo pipefail
root=$(git rev-parse --show-toplevel)
rev=$(git rev-parse HEAD)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
export BLOOD_PKG_ALLOW_LOCAL=1
cp "$root/examples/inbox/main.blood" .
cat > package.blood <<EOF
Package {
    name: "inbox"
    entry: "inbox.main"
    deps: [
        Dep { name: "dataloader", source: .Git { url: "file://$root", rev: "$rev", path: "dataloader" } }
        Dep { name: "graphql", source: .Git { url: "file://$root", rev: "$rev", path: "graphql" }, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
        Dep { name: "graphql_pg", source: .Git { url: "file://$root", rev: "$rev", path: "plugins/postgres" }, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
        Dep { name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
        Dep { name: "pg", source: .Blood, caps: [.Clock, .Fs, .Net, .Random] }
    ]
    grants: [
        Grant { via: ["http", "schedule"], caps: [.Clock] }
        Grant { via: ["http", "tls"], caps: [.Fs] }
        Grant { via: ["http", "tls.io"], caps: [.Fs, .Net] }
    ]
}
EOF
blood pkg lock
blood build inbox.main --release -o server
python3 -B "$root/scripts/inbox.py" ./server
