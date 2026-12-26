# Two mailboxes on one reactor

The [inbox](main.blood) serves a typed GraphQL API on loopback. Two
mailboxes share sender IDs and a PostgreSQL pool. A sender named `captain`
is Ada in the north and Lin in the south. A retired sender missing from
the north stays `null` even when the south has that ID.

## Run the integration test

From a committed checkout on Linux with Blood 0.0.19, Python 3.10+,
`taskset`, PostgreSQL tools and `pg_stat_statements`, run as a non-root user:

```sh
export PATH="$(pg_config --bindir):$PATH"
bash scripts/inbox.sh
```

The script installs the local Git revision in a fresh package, builds
the app and starts a disposable database. It checks authentication before
any SQL, cross-mailbox reuse of persisted queries, exact SQL counts, empty
pages, mutation ordering and a SIGTERM with a page read blocked in PostgreSQL.
It runs the server with one Blood thread.

## Try the API

For a manual run, use a **disposable local cluster**. In its `postgres`
database create a `reader` login with a random password, SCRAM authentication
on `127.0.0.1`, `default_transaction_read_only=on` and `statement_timeout='2s'`.
Apply [seed.sql](seed.sql) as the database owner. Set `INBOX_PASSWORD`
to the reader password and `INBOX_DB_PORT` if the port differs from 5432.
Use separate random tokens for the two mailboxes:

```sh
export INBOX_NORTH="$(openssl rand -hex 32)"
export INBOX_SOUTH="$(openssl rand -hex 32)"
blood pkg fetch
BLOOD_THREADS=1 blood run inbox.main -- 4000 &
```

```sh
inbox() {
  curl -sS http://127.0.0.1:4000/graphql \
    -H "Authorization: Bearer $1" -H 'Content-Type: application/json' \
    --data-binary "$2"
}
inbox "$INBOX_NORTH" '{"query":"mutation{setPageSize(size:2)}"}'
inbox "$INBOX_NORTH" '{"query":"{pageSize messages{cursor subject sender}}"}'
inbox "$INBOX_NORTH" '{"query":"{messages(before:2){cursor subject sender}}"}'
inbox "$INBOX_SOUTH" '{"query":"{pageSize messages{cursor subject sender}}"}'
```

The first page runs newest first. Pass its last cursor as the exclusive
`before` bound. Page size defaults to 20, accepts 1–50 and resets on restart.
The server snapshots the mailbox and size when it authenticates each request.
SQL always binds the mailbox from this snapshot. Aliases requesting different
pages share one query; each unique sender is fetched once per operation.
Omit `sender` to skip the second query. Both reads use `ReadBatches` with
eight leases; exhaustion returns `OVERLOADED`. The example only provides
database access on the configured reactor. Direct execution of its database
sources returns a field error.

SIGINT and SIGTERM start a drain. The listener allows five seconds for
shutdown and each operation has a 1.5 second execution budget. This is a local
example: static credentials, process-local preferences, no TLS and a
pre-alpha runtime with unaudited crypto. Keep it off public networks.
