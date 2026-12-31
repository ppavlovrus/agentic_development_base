# agentic_development_base

[![CI](https://github.com/ppavlovrus/agentic_development_base/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ppavlovrus/agentic_development_base/actions/workflows/ci.yml)

The agent-development base for Rust: everything an AI agent needs to run
Rust projects the way the Python stack works with skills and contracts —
not a one-off scaffold, but a reusable harness.

Components:

- **`skills/rust-development/`** — the universal Rust skill (installed into
  your agent's skills directory, loaded on every Rust task): agent workflow,
  crate/API verification, async, ownership, traits, error handling, testing,
  style gates — plus a deep `reference.md` (tokio, sqlx, lapin, redis,
  tracing, CLI and MCP server patterns).
- **`templates/rust-service/`** — a working, fully tested service template
  (axum + PostgreSQL/sqlx + Redis + RabbitMQ, 5-crate clean-architecture
  workspace, compile-time checked SQL, testcontainers integration tests,
  CI) **with an enforcement harness** (PreToolUse agent hook → git hook →
  CI: conventional commits, push safety, content rules on new lines).
  Copy it to start a new service project in minutes.
- **`templates/rust-cli/`** — a working, fully tested CLI template (single
  crate: clap subcommands, blocking `reqwest` with politeness invariants,
  lossless wire models, atomic file store, offline mock-server tests) with
  the same enforcement harness. Copy it to start a console tool in minutes.
- **`harness/`** — the single source of that enforcement harness. The
  templates hold copies under `tools/harness/`; CI fails when a copy drifts
  from the source or when the lint table drifts between the skill and the
  templates.

## Install

Clone the repo wherever convenient, then run the installer — ZCode, Claude
Code and every SKILL.md-compatible agent:

```bash
git clone https://github.com/ppavlovrus/agentic_development_base ~/agentic-dev-base
~/agentic-dev-base/install.sh                                 # ZCode: ~/.zcode/skills
~/agentic-dev-base/install.sh --skills-dir ~/.claude/skills   # Claude Code (or any other hub)
```

It symlinks the `rust-development` skill and installs the third-party
companions below into the hub's skills directory. Re-running is safe (adds
what is missing, re-points symlinks); `--update` also fast-forwards the
third-party clones.

This repo stays the source of truth: edit the skill here, commit; the
symlink picks changes up on the next session.

## Third-party skills

Some deep topics are covered by external skills instead of ours — installed
by `install.sh` outside this repo (like cargo dependencies), never vendored in.
All three sources are MIT.

| Skill | Source | Use it for |
|---|---|---|
| `rust-skills` | [leonardomso/rust-skills](https://github.com/leonardomso/rust-skills) | 268 curated language rules (unsafe, macros, numerics, API design) |
| `postgresql-best-practices` | [microsoft/postgres-skills](https://github.com/microsoft/postgres-skills) | SQL and schema depth |
| `rust-review` | [morganlinton/BeautifulRust](https://github.com/morganlinton/BeautifulRust) | a prioritized review of Rust code or a diff: every finding with `file:line`, the rule it breaks and a fix |
| `rust-port` | [morganlinton/BeautifulRust](https://github.com/morganlinton/BeautifulRust) | porting C/C++/Python/Go/JS/TS to idiomatic Rust, tests first |

Sources are cloned (shallow) into `~/agent-skills/`, one symlink per skill.
Cross-linked from `skills/rust-development` (SKILL.md → review and port;
`reference.md` #sqlx → postgresql-best-practices, header → rust-skills) and
the service template's `skills/sql-and-migrations.md`. `rust-development`
stays the single entry point; the external skills own the depth.

Deliberately **not** installed from BeautifulRust: `rust-best-practices`
(triggers on every Rust task and overlaps `rust-skills`; `rust-review` and
`rust-port` work without it) and its remote MCP server (`cargo search` +
`cargo info` cover the crate lookups offline).

## Start a new service project

```bash
cp -r ~/agentic-dev-base/templates/rust-service ~/my-service
cd ~/my-service
cp .env.example .env
just setup && just check && just run
```

Details, conventions and task recipes live in
[`templates/rust-service/AGENTS.md`](templates/rust-service/AGENTS.md) —
that contract applies inside every project created from the template.

## Start a new CLI project

```bash
cp -r ~/agentic-dev-base/templates/rust-cli ~/my-cli
cd ~/my-cli
just setup && just check
```

Details, conventions and the rename checklist live in
[`templates/rust-cli/AGENTS.md`](templates/rust-cli/AGENTS.md) — that
contract applies inside every project created from the template.

## Update the harness in an existing project

The enforcement harness has one source, `harness/`; every project created
from a template holds a copy under `tools/harness/` plus the host hook
configs. To bring a project up to date (from this repo's root, Python 3.10+):

```bash
python3 harness/sync.py --check --target ~/my-service   # shows the plan, writes nothing
python3 harness/sync.py --target ~/my-service           # applies it
```

Sync overwrites the shipped files and the host hook configs (`.githooks/`,
`.zcode/`, `.claude/`, `.codex/`) and removes files it no longer ships. It
never touches the project's own `tools/harness/rules.local.json` and
`tools/harness/tests/test_local_rules.py`. Run the project's
`just harness-test` afterwards.

A project adds its own rules in `tools/harness/rules.local.json` — the same
schema as `rules.json`, rule ids unique across both files — with a test next
to it.

## Repo map

```
skills/rust-development/   universal Rust skill (SKILL.md + reference.md)
install.sh                 installs the skill + third-party companions into an
                           agent's skills directory (idempotent)
harness/                   enforcement harness: the single source (engine, tests,
                           host hook configs) + sync.py and check_lints.py
templates/rust-service/    service template (see its own AGENTS.md)
templates/rust-cli/        CLI template (see its own AGENTS.md)
.github/workflows/ci.yml   CI for this repo's copies of the templates
templates/*/.github/workflows/ci.yml   ships with each template:
                           lands at the new project's root on `cp -r`
```

## License

Apache-2.0 — see [LICENSE](LICENSE). Projects you create from the template are
yours to license as you choose.
