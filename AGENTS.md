# AGENTS.md — the harness repository contract

This is the agent-development base for Rust: a universal skill plus two
project templates (a service and a CLI). The repository itself is NOT a
project: nothing here is built or deployed.

## Map

| Path | What it is | For whom |
|---|---|---|
| `skills/rust-development/` | The universal Rust development skill (SKILL.md + reference.md). Installed by `install.sh` as a symlink into an agent's skills directory (`~/.zcode/skills/`, `~/.claude/skills/`, ...) | Any agent on a Rust task |
| `install.sh` | Installs the skill plus the third-party companion skills it cross-links: shallow clones into `~/agent-skills/`, one symlink per skill. Idempotent (`--update` fast-forwards the clones) | A new machine, or another agent hub |
| `templates/rust-service/` | A working service template (axum + PostgreSQL + Redis + RabbitMQ) + the hard layer (gate hooks, git hook, CI). Copied wholesale into a new project | Starting a service project |
| `templates/rust-cli/` | A working CLI template (single crate: clap, blocking reqwest, polite HTTP, mock-server tests) + the same hard layer. Copied wholesale into a new project | Starting a console-tool project |
| `.github/workflows/ci.yml` | This repo's CI for the templates (working-directory `templates/rust-service`, job `cli` with explicit overrides) | Checking both templates in this repo |
| `templates/*/.github/workflows/ci.yml` | The CI that travels with each template: lands at the new project's root and works as is | The hard layer in projects created from the templates |

## Working with this repository

- Edit the skill here and commit it; the agent's skills directory holds a symlink — there is no separate copy.
- Edit a template inside `templates/`; after any change run that template's gate (`cd templates/rust-service && just check && just test-int`, or `cd templates/rust-cli && just check`) — every template must stay green at all times, that is its main invariant. Prefix `SQLX_OFFLINE=true` when the service template's database container is not running: its committed `.sqlx/` cache is what the gate checks against.
- The clippy lint table is the same in both templates (`Cargo.toml` + `clippy.toml`) and in the skill (`reference.md` → Tooling): change all three together.
- Third-party skills are never vendored: a skill that `rust-development` cross-links goes into the tables in `install.sh`, and the README says what it is for.
- Do not mix zones: universal rules live in the skill; the rules of a concrete service project live in `templates/rust-service/AGENTS.md` (they apply only inside projects created from the template); a single pointer line to the skill lives in the global AGENTS.md of your agent hub (e.g. `~/.zcode/AGENTS.md`).
- Language: the skill and this root contract are English (public-repo convention); the template's own contracts stay as they evolved there (Russian/English).
- Commits in this repo are Conventional Commits (a single line `type(scope): description`): CI checks them on PRs (job `harness`), the same as in projects created from the template.

## Skills: a separate skill or a section

The default is one universal `rust-development` skill. Our stack's depth lives in `reference.md` sections; deep adjacent topics live in third-party skills with a cross-link (never vendored; installed by `install.sh`). Create a separate narrow skill only when at least one of these holds:

- the topic has grown past ~150–200 lines and is needed in every Rust project — carve it out of `reference.md` to save context;
- the technology is needed outside the Rust stack too — other agent hubs will reuse the skill;
- a quality third-party skill exists — add it to `install.sh`; do not write your own copy.

Technologies with no live practice yet (Kafka etc.) are not added ahead of time: a section appears with the first real project and is written from actual practice.

## Starting a project from a template

`cp -r templates/rust-service <new repo>` for an HTTP service, or `cp -r templates/rust-cli <new repo>` for a console tool → then follow the template's README (`just setup`). Inside the new project its own AGENTS.md applies (renaming crates and adapting the project is the norm).
