# rust-cli template

A working single-binary Rust CLI: clap subcommands, a sequential and
polite HTTP client (blocking `reqwest`, no async runtime), lossless wire
models (`#[serde(flatten)] extra`), an atomic file store under `data/`,
offline tests with a hand-rolled mock server, and the full enforcement
harness (agent gate, git hook, CI).

The shipped demo talks to a placeholder API (`https://api.example.com`)
with two commands:

| Command | Auth | What it does |
|---|---|---|
| `items` | no | fetch every item (paginated), merge into `data/items.json`, print |
| `show <ID>` | yes | login, fetch one item, merge into the index, print |

## Start a project

```sh
cp -r templates/rust-cli ~/my-cli
cd ~/my-cli
just setup      # .env from .env.example + git hooks
$EDITOR .env    # APP_BASE_URL; APP_EMAIL / APP_PASSWORD if the API needs them
just check      # fmt + clippy -D warnings + offline tests
```

Then rename the crate, the clap `name`, the `APP_` env prefix and the
User-Agent (one grep for `app` and `APP_`) and replace the demo domain —
models, endpoint paths, commands and fixtures — with your real API. The
contract is in [AGENTS.md](AGENTS.md); the tests define the wire
expectations, rewrite them together with the models.

## Demo API contract (what the mock tests assume)

- `POST /api/v1/auth/token` `{username, password}` →
  `{access_token, refresh_token, ...}`
- `POST /api/v1/auth/refresh` `{refresh_token}` → the same shape
- `GET /api/v1/items?skip=&limit=` → JSON array (public, paginated)
- `GET /api/v1/items/{id}` → one item (auth required)

## Politeness

One request at a time, >=400 ms apart, 30 s timeout, up to 3 attempts
on 5xx/429/network errors with a 1 s / 2 s backoff, one token refresh
per 401, honest User-Agent. Never parallel — by design.

## Development

```sh
just check         # fmt + clippy -D warnings + offline tests
just harness-test  # enforcement layer self-tests
```

Tests run against synthetic fixtures in `tests/fixtures/` and a local
mock server (`tests/api.rs`, `std::net` only) — no network, no extra
dependencies.
