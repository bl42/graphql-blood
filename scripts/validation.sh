#!/usr/bin/env bash
set -euo pipefail
root=$(git rev-parse --show-toplevel)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/examples/greetings"
cp "$root"/*.blood "$root"/package.lock "$work/"
cp -R "$root/dataloader" "$root/graphql" "$root/plugins" "$work/"
cp -R "$root/examples/configured" "$root/examples/diagnostics" "$root/examples/concurrent" "$root/examples/subscriptions" "$root/examples/realtime" "$work/examples/"
cp "$root/examples/greetings/package.blood" "$work/examples/greetings/"
cp "$root/scripts/validation-driver.txt" "$work/examples/greetings/main.blood"
cp "$root/scripts/validation.mjs" "$work/"
upstream=${1:-"$work/graphql-js"}
spec=${2:-"$work/graphql-spec"}
cd "$work"
if [[ $# == 0 ]]; then
    git clone --quiet --depth 1 --branch v17.1.0 https://github.com/graphql/graphql-js.git "$upstream"
fi
test "$(git -C "$upstream" rev-parse HEAD)" = a58e1fb9c38e3483ee7ac9380e11cd1715ebe5e6
if [[ $# -lt 2 ]]; then
    git clone --quiet --depth 1 --branch September2026 https://github.com/graphql/graphql-spec.git "$spec"
fi
test "$(git -C "$spec" rev-parse HEAD)" = ef3debf9f734bc3e3363877dd7c95e3d2e4340bb
blood pkg fetch
blood build greetings.main -o "$work/validate"
npm install --prefix "$work" --no-save --ignore-scripts --no-audit graphql@17.1.0
node validation.mjs "$work/validate" "$upstream" "$spec"
