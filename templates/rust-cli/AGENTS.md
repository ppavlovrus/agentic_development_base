# AGENTS.md — the rust-cli template contract

A single-binary Rust CLI that talks to a JSON REST API — sequential,
polite, no async runtime — and stores what it finds as local files.
Shipped with a placeholder demo API (`api.example.com`): a real project
replaces the demo domain and keeps the layout and the invariants.

## Map

| Path | Role |
|---|---|
| `src/main.rs` | CLI surface (clap derive) and dispatch |
| `src/config.rs` | env + optional `.env`; credentials come only from the environment |
| `src/models.rs` | wire models; unknown fields survive in `extra` via `#[serde(flatten)]`, so stored JSON is lossless |
| `src/api.rs` | the only HTTP module — sequential, throttled, retrying (see below) |
| `src/store.rs` | `data/` output: `items.json` merged by id, atomic writes |
| `src/commands.rs` | subcommand implementations and printing |
| `tests/fixtures/` | synthetic API responses (no token material, no credentials) |
| `tools/harness/` | hard layer synced from `agentic_development_base` (`harness/`) — never edit here; own rules go into `rules.local.json` |

## Starting a project from this template

1. `cp -r` the template, then `just setup`.
2. Rename: the crate (`Cargo.toml`), the clap `name` in `main.rs`, the
   `APP_` env prefix (`config.rs`, `.env.example`), the User-Agent in
   `api.rs` — one grep for `app` / `APP_` finds them all.
3. Replace the demo domain: wire models (`models.rs`), endpoint paths
   (`api.rs`), commands, and rewrite the synthetic fixtures to match the
   real API. The tests define the contract — keep them green.
4. Point `APP_BASE_URL` at the real API (see `.env.example`).

## The politeness contract (the main invariant)

Assume the API is a small service, not a quota'd data source. The
client is fully sequential by design: one request at a time, >=400 ms
apart, a meaningful User-Agent, one login per run. Never add
concurrency, batch endpoints or a smaller throttle without discussing it
first. Retries only on 5xx/429/network errors with a 1 s / 2 s backoff;
4xx is never retried (except the single 401 refresh). Login and refresh
themselves are single-shot: failing auth is loud, not retried.

## Cycle before "done"

`just check` = fmt + clippy `-D warnings` + tests. The lint table in
`Cargo.toml` (from BeautifulRust) is the policy: fix the code, or suppress
with `#[expect(clippy::..., reason = "...")]` on the narrowest item —
`#[allow]` is itself a lint. Tests are offline:
synthetic fixtures, temp dirs and a local mock server — no network. For
API-touching changes the acceptance check is a live smoke against the
real API with real credentials.

## Credentials

`APP_EMAIL` / `APP_PASSWORD` via env or `.env` (gitignored;
`.env.example` documents the keys). Never in the repo, never logged,
never printed. Tokens live in memory for one run only.

## Hard layer

Copied from `agentic_development_base`: the agent gate (`.zcode/`,
`.claude/`, `.codex/`), the git hook `.githooks/commit-msg`, and CI.
Conventional Commits, single `-m`; no `--no-verify`, no direct pushes
to `main`. `just hooks` wires the hook up; `just harness-test`
self-tests it. The harness has one source, `harness/` in
`agentic_development_base`: update this copy with
`python3 harness/sync.py --target <this project>` from that repo's root;
never edit `tools/harness/` or the hook configs here, the next sync
overwrites them. Own rules go into `tools/harness/rules.local.json` (+ a
test in `tests/test_local_rules.py`). The service template's `println!`
rule is that template's own overlay, not part of the shared harness — a
CLI prints its output legitimately.

## Conventions

- Errors: typed `ApiError` (thiserror) in `api.rs`; `anyhow` above it.
- Wire time, if the API has it, is RFC 3339 strings; parse only for
  display (the `time` crate: add the `parsing` and `formatting`
  features — both are opt-in).
- `data/` is output, gitignored and re-downloadable; the store is
  incremental — existing records merge by id, a corrupt index is an
  error, never a silent reset.
- Comments in English; commit messages follow the hard layer above.
