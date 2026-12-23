# AGENTS.md — the harness repository contract

This is the agent-development base for Rust: a universal skill plus a service
template. The repository itself is NOT a project: nothing here is built or
deployed.

## Map

| Path | What it is | For whom |
|---|---|---|
| `skills/rust-development/` | The universal Rust development skill (SKILL.md + reference.md). Installed as a symlink into an agent's skills directory (`~/.zcode/skills/`, `~/.claude/skills/`, ...) | Any agent on a Rust task |
| `templates/rust-service/` | A working service template (axum + PostgreSQL + Redis + RabbitMQ) + the hard layer (gate hooks, git hook, CI). Copied wholesale into a new project | Starting a service project |
| `.github/workflows/ci.yml` | This repo's CI for the template (working-directory `templates/rust-service`) | Checking the template in this repo |
| `templates/rust-service/.github/workflows/ci.yml` | The CI that travels with the template: lands at the new project's root and works as is | The hard layer in projects created from the template |

## Working with this repository

- Edit the skill here and commit it; the agent's skills directory holds a symlink — there is no separate copy.
- Edit the template inside `templates/rust-service/`; after any change run its gate (`cd templates/rust-service && just check && just test-int`) — the template must stay green at all times, that is its main invariant.
- Do not mix zones: universal rules live in the skill; the rules of a concrete service project live in `templates/rust-service/AGENTS.md` (they apply only inside projects created from the template); a single pointer line to the skill lives in the global AGENTS.md of your agent hub (e.g. `~/.zcode/AGENTS.md`).
- Language: the skill and this root contract are English (public-repo convention); the template's own contracts stay as they evolved there (Russian/English).
- Commits in this repo are Conventional Commits (a single line `type(scope): description`): CI checks them on PRs (job `harness`), the same as in projects created from the template.

## Skills: a separate skill or a section

The default is one universal `rust-development` skill. Our stack's depth lives in `reference.md` sections; deep adjacent topics live in third-party skills with a cross-link (never vendored; installation per README). Create a separate narrow skill only when at least one of these holds:

- the topic has grown past ~150–200 lines and is needed in every Rust project — carve it out of `reference.md` to save context;
- the technology is needed outside the Rust stack too — other agent hubs will reuse the skill;
- a quality third-party skill exists — install it following the README pattern; do not write your own copy.

Technologies with no live practice yet (Kafka etc.) are not added ahead of time: a section appears with the first real project and is written from actual practice.

## Starting a project from the template

`cp -r templates/rust-service <new repo>` → then follow the template's README (`just setup`). Inside the new project its own AGENTS.md applies (renaming crates and adapting the project is the norm).
