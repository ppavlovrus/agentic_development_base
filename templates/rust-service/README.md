# rust-service template

A Rust service template built for agent-driven development: a working, fully
tested vertical slice (entity → repository → service → HTTP API → background
worker) rather than a folder of instructions. Agents copy live patterns from
the Task example; the compiler enforces the architecture.

Part of the `agentic_development_base` harness: **copy this directory to
start a new project** (`cp -r templates/rust-service ~/my-service`),
then follow the Quickstart below.

**Stack**: Rust (edition 2024) · axum · PostgreSQL + sqlx (compile-time checked
queries) · Redis · RabbitMQ (lapin) · tokio · tracing. Clean Architecture as a
5-crate cargo workspace where layer boundaries are compile errors, not
conventions — plus an enforcement harness (agent hooks → git hook → CI) for
the rules a compiler cannot check.

## Prerequisites

- Rust via [rustup](https://rustup.rs) (the version is pinned in `rust-toolchain.toml`)
- Docker (with the daemon running)
- [`just`](https://github.com/casey/just) — `cargo install just` or `brew install just`
- [`sqlx-cli`](https://github.com/launchbadge/sqlx) — `cargo install sqlx-cli --no-default-features --features postgres,rustls`
- Python 3.10+ anywhere in PATH (for the enforcement harness; the `tools/harness/gate` wrapper picks the first suitable interpreter itself)

## Quickstart

```bash
cp .env.example .env
just setup        # docker: postgres/redis/rabbitmq + migrations
just check        # fmt + clippy -D warnings + unit tests
just run          # HTTP API on :8080
```

```bash
curl -X POST localhost:8080/api/tasks -H 'content-type: application/json' -d '{"title":"hello"}'
curl localhost:8080/api/tasks
```

In a second terminal: `just run-worker` — it consumes `task.created` events
into a Redis counter (`redis-cli get stats:tasks_created` to see it).

Integration tests spin throwaway containers via testcontainers:

```bash
just test-int
```

RabbitMQ management UI: http://localhost:15672 (app/app).

## Layout

```
crates/domain   pure business logic (no infra deps allowed)
crates/app      use cases over domain traits
crates/infra    sqlx / redis / lapin implementations, config, telemetry
crates/server   axum HTTP API (binary)
crates/worker   RabbitMQ consumers (binary; remove for single-task projects)
tools/harness   enforcement gate: agent PreToolUse hook, git hook, content rules
```

## Enforcement harness

Rules a compiler cannot check are enforced in code on three levels
(approach inspired by the agent-starter-kit guide): a **PreToolUse agent
hook** (denies before the action runs, with a "Do this instead" hint), a
**git hook** (`.githooks/commit-msg`, wired by `just setup` / `just hooks`),
and **CI** (`.github/workflows/ci.yml` ships with this template and lands at
your new project's repo root: commit format + content rules on new lines for
pull requests).

Enforced today: Conventional Commits with `-m` (a second `-m` may carry the
body); no `--no-verify`, no force push (`--force-with-lease` to your own
branch is fine), no direct pushes to `main`/`master`, no ambiguous push
destinations (`--all`, multi-branch `push.default`), no `core.hooksPath`
tampering; added lines must not contain private/AWS keys, `dbg!`, or
`println!` in library code. Add your own rules in
`tools/harness/rules.local.json` (+ a test in `tools/harness/tests/`); the
rest of `tools/harness/` is synced from `agentic_development_base`
(`harness/sync.py --target`), so change it there, not here. Self-check:
`just harness-test`. The
hook config ships for ZCode (`.zcode/config.json`), Claude Code
(`.claude/settings.json`) and Codex (`.codex/hooks.json`).

The gate is a seatbelt, not a security boundary: it parses the command line
heuristically and cannot see indirect execution (scripts, aliases, shells
spawned by builds). Authoritative protection — protected branches,
force-push policy, required checks — belongs to the git server.

## For agents and humans

- [`AGENTS.md`](AGENTS.md) — the agent contract: boundaries, quality gate,
  conventions, known shortcuts.
- [`skills/`](skills/) — task recipes: add-entity, add-endpoint, add-consumer,
  SQL & migrations, testing (in Russian).

CI (`.github/workflows/ci.yml`): fmt, clippy, unit tests, offline SQL cache
check, testcontainers integration tests, release build — all offline-safe via
the committed `.sqlx/` cache.
