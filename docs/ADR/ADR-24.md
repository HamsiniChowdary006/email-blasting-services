# ADR-24

Decision: the account service can store its state in Postgres
(Supabase, session pooler) instead of the local SQLite file, selected
only by the `SERVICE_DATABASE_URL` environment variable. With no URL
set, local development keeps using SQLite at `SERVICE_DATABASE_PATH`
exactly as before; setting both variables is a startup error, so the
active database is never ambiguous. The connection string, which
contains the database password, lives only in the host environment:
never in code, the repository, logs, or the desktop app, and settings
reprs hide it. Startup validation fails closed on a malformed URL
(wrong scheme, missing user, password, host or database name), on a
remote database without `sslmode=require` (or `verify-ca` /
`verify-full`), on production without a strong sslmode even on
loopback, and on placeholder passwords outside loopback development.

Driver: `psycopg==3.3.11` plus `psycopg-binary==3.3.11` are added to
the runtime dependencies and `ALLOWED_DEPS.txt`. The binary wheel
ships libpq, so the hosted service needs no system Postgres client
library. psycopg is isolated to `service/infra/postgres_db.py` by an
import-linter contract and the matching custom check, the same way
boto3 and sqlite3 are isolated. Connections use
`prepare_threshold=None`, which disables psycopg's automatic prepared
statements: a pooler may hand consecutive statements to different
server connections (and Supabase's transaction pooler cannot keep
prepared statements at all), so preparing would fail intermittently
in production while passing locally. The cost is negligible at this
service's query volume. `autocommit=True` plus explicit
BEGIN/COMMIT/ROLLBACK mirrors the SQLite adapter's transaction
semantics, and one connection guarded by a lock matches the
single-process service, with TCP keepalives so the pooler does not
drop the idle connection between requests; a dropped connection
still fails the request rather than silently retrying a write
whose outcome is unknown. The desktop app never imports the
service package, so the driver is not bundled into the .exe.

One repository layer serves both databases. Repositories keep issuing
the same parameterized SQL literals (still machine-checked); the
Postgres adapter translates only the dialect differences:
`?` placeholders become `%s` (literal `%` escaped), account and
document inserts gain `RETURNING id` for the new id, and the webhook
`INSERT OR IGNORE` becomes `ON CONFLICT (event_id) DO NOTHING`.
SQLite-only SQL (PRAGMA, `INSERT OR ...`, `pragma_table_info`) is
refused by the adapter instead of being sent. Column types are kept
identical in meaning (INTEGER flags, TEXT ISO-8601 timestamps, BYTEA
document content, identity primary keys), and both adapters return
rows as name-to-value mappings, so no repository code branches on the
backend. The SQL-literal check exemption is extended from the mailer
migrator to the two service database adapters and their test
double, the only files that execute already-literal repository SQL
after translation; every other
file, repositories included, stays literal-checked, and parameters are
always bound separately, never interpolated.

Schema creation is the migration mechanism, as with SQLite: startup
runs `CREATE TABLE IF NOT EXISTS` for every table plus
`ADD COLUMN IF NOT EXISTS` for columns added after the first schema,
inside one transaction, so a fresh Supabase project and an older
partial schema both converge and restarts are no-ops. There is no
down migration. Rollback before real accounts exist is unsetting
`SERVICE_DATABASE_URL`, which returns the service to the local SQLite
file; data written to Postgres is not copied back, so after launch
the Postgres database is the record and rollback means restoring from
a Supabase backup, not switching variables. The demo seed refuses to
run while a database URL is set, so demo data can never reach
Postgres.

Not yet verified: this slice was tested with a fake psycopg
connection and SQLite parity tests only. The first hosted start
against the real Supabase project (session pooler, `sslmode=require`)
must confirm schema creation, signup/OTP, identity webhook replay
handling and licence issue before the service is pointed at users.
