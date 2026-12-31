# Rust Development Reference

Deep-dive companion to [SKILL.md](SKILL.md). Anchors: workspace · cli · mcp ·
ownership · traits · tokio · sqlx · lapin · redis · tracing · testing ·
tooling · debugging.

> Deep language rules (unsafe, macros, const generics, numerics, API design,
> naming, docs) → load the `/rust-skills` skill (leonardomso/rust-skills,
> MIT; see the harness README for installation): a curated, compile-checked
> corpus of 268 rules. This reference covers our workflow and stack; defer
> language-depth questions to that corpus.

> Reviewing Rust code or a diff → `/rust-review`; porting from C/C++/Python →
> `/rust-port` (both from morganlinton/BeautifulRust, MIT; installed by the
> harness's `install.sh`). They are separate skills, not sections of this file.

## Workspace {#workspace}

### Layout ladder

Start small; escalate only when it hurts:

1. **Single crate** — `src/main.rs` + modules. Right answer for CLIs and
   small services.
2. **One lib crate + thin bins** — `src/lib.rs` (everything testable) and
   `src/bin/*.rs` (composition roots) when 2 binaries share logic.
3. **Cargo workspace** — several `[[bin]]`s with distinct deps/teams/release
   cadence, or when you want *compiler-enforced* layer boundaries (a `domain`
   crate that cannot depend on `sqlx` even if an agent tries — holds while
   the manifests stay as written; a manifest edit needs review, and a
   `cargo metadata` assertion in CI can guard the boundary mechanically).

### Workspace skeleton

```toml
# root Cargo.toml
[workspace]
resolver = "3"
members = ["crates/domain", "crates/app", "crates/infra", "crates/server", "crates/worker"]

[workspace.dependencies]        # single source of versions
tokio = { version = "1", features = ["macros", "rt-multi-thread", "signal"] }
sqlx = { version = "0.9", default-features = false, features = ["runtime-tokio", "tls-rustls", "postgres", "uuid", "chrono", "migrate", "macros"] }
domain = { path = "crates/domain" }

# [workspace.lints.*]: the full table, see "Lint table" under Tooling
```

Every member crate: `[lints] workspace = true` and
`dep = { workspace = true }`.

### Feature flag pitfalls

- Features are **additive and unified** across the graph: if any crate
  enables `sqlx/runtime-async-std`, it merges with tokio. Prefer
  `default-features = false` + explicit features everywhere you care.
- Executors are feature-picked (`lapin` default = tokio; `sqlx` needs
  `runtime-tokio` or every await panics).
- Optional integrations behind your own features:
  `otlp = ["dep:opentelemetry-otlp"]` keeps heavy deps out of default builds.
- Gate with `--all-features`: code behind a feature is not compiled until the
  feature is on, so a plain `cargo clippy` never checks it.

### Toolchain and editions

- `rust-toolchain.toml` with a pinned channel keeps every machine and CI on
  the same compiler.
- Edition 2024 is the current default for new projects (`let-else` chains,
  `if let` && chains, RPIT in traits stabilized in this era).
- Commit `Cargo.lock` for applications/bins; libraries usually don't.

---

## Command-line apps {#cli}

Built from live practice (heat-scanner, 2026-12); the executable shape
ships as `templates/rust-cli`.

### Layout

Single crate: `src/main.rs` holds only the clap surface and dispatch;
everything else is library modules (`lib.rs` + `pub mod`), so
integration tests in `tests/` reach the real code. Printing lives in
the command layer — the CLI edge, not the library.

### Blocking by default

A CLI that walks one API does not need tokio: `reqwest::blocking`
(default-features = false, features = ["blocking", "json", "query",
"rustls", "charset", "http2"]). Reach for async only when the tool is
inherently concurrent. reqwest 0.13 gotchas, both verified the hard way:
the `.query()` method is behind the `query` feature; the TLS feature is
named `rustls`, not `rustls-tls`.

### Shape

- clap derive: `#[derive(Parser)] struct Cli` + a `Subcommand` enum;
  constrain values with `clap::value_parser!(u32).range(1..=366)`.
- `main() -> anyhow::Result<()>`: an `Err` prints `Error: ...` to stderr
  and exits 1 — the CLI error contract for free.
- Init `tracing` to **stderr** (`.with_writer(std::io::stderr)`) so logs
  never interleave printed data on stdout; `RUST_LOG` via `EnvFilter`,
  default `info`.
- Config: real env vars win over an optional `.env` (a ~20-line parser
  beats the dotenvy dependency). Keep it testable without the process
  env: `Config::from_sources(file_vars, lookup)`.
- Wire models: type only the fields the code reads, flatten the rest
  into `extra: BTreeMap<String, Value>` — stored JSON stays lossless
  when the API grows fields (a roundtrip test proves it).
- Store: merge-by-id index, atomic writes (tmp + `fs::rename`),
  fail-closed on a corrupt index — never a silent reset.

### Politeness

For small/community APIs: sequential requests with a global >=400 ms
throttle, retries only on 5xx/429/network errors with a 1 s / 2 s
backoff, 4xx never, one token refresh per 401, single-shot auth,
honest User-Agent. The
invariant lives in the template's AGENTS.md;
`templates/rust-cli/tests/api.rs` verifies it offline against a
hand-rolled `TcpListener` mock server — std only, no mock framework
dependency.

### Dates

Wire time is RFC 3339 strings; parse only for display. The `time`
crate: `OffsetDateTime::parse`/`format` need the `parsing` and
`formatting` features — both are opt-in.

---

## MCP servers {#mcp}

Built from live practice (heat-mcp, 2026-12) on the official SDK
[`rmcp`](https://docs.rs/rmcp) 3.17 (Apache-2.0, MSRV 1.88). Every API fact
below was read from the 3.17.1 registry source — re-verify against the
pinned version before relying on it, the crate moves fast.

### Shape

- One more thin front-end over the core crate, a workspace member next to
  the CLI: `src/lib.rs` re-exports `server` (the tools), `dto` (argument
  and output types) and `error`; `src/main.rs` is only the composition root
  (logging, config, one client, `serve(stdio())`), so integration tests
  reach the real code.
- Dependencies: `rmcp = { version = "3", default-features = false,
  features = ["server", "macros", "transport-io"] }` plus a direct
  `schemars = "1"` for the DTOs; dev-dependencies `client` and
  `transport-child-process` to test with the real client.
- A tool is a documented async method:

  ```rust
  #[tool_router]
  impl Server {
      /// Tournaments of one city. Three to five requests, about two
      /// seconds; public data, no credentials.
      #[tool(annotations(read_only_hint = true, idempotent_hint = true))]
      async fn list_events(
          &self,
          Parameters(args): Parameters<ListEventsArgs>,
      ) -> Result<Json<ListEventsOutput>, ToolError> {
          self.list(args).await.map(Json)
      }
  }

  #[tool_handler(instructions = "…")]
  impl ServerHandler for Server {}
  ```

  Name = the function name; description = the whole doc comment (so no
  `# Errors` section in there) — write it for the calling agent: what comes
  back, what it costs (requests, seconds), what it needs. `Json<T>`
  (`T: Serialize + JsonSchema + 'static`) becomes `structuredContent` with a
  text copy and `outputSchema`; keep `T` a struct — a non-object root
  (`Vec`, `Option`, an enum) loses `structuredContent` for older peers.
  Return **projections** (ids, names, the few fields that answer a
  question), not the lossless wire models the core stores.

### stdout is the protocol

A stdio server writes JSON-RPC on stdout: one stray `println!`, `dbg!` or
panic message corrupts the stream. `tracing` to stderr
(`.with_writer(std::io::stderr)`), `print_stdout` stays on, startup
failures are `tracing::error!` + `ExitCode::from(1)`. The hub launches the
server with its own working directory: every path from the configuration
must be absolute (refuse with a message naming the variable otherwise).
Secrets come from the environment or from a file the environment names —
the hub's config then holds a path, not the secret.

### A blocking core behind an async server

- Do not rewrite a sequential, throttled API client in async — bridge it:

  ```rust
  async fn heat<T, F>(&self, call: F) -> Result<T, ToolError>
  where
      T: Send + 'static,
      F: FnOnce(&mut HeatClient) -> Result<T, ApiError> + Send + 'static,
  {
      let heat = Arc::clone(&self.heat);
      tokio::task::spawn_blocking(move || with_client(&heat, call))
          .await
          .map_err(ToolError::from)?
          .map_err(ToolError::from)
  }
  ```

  `with_client` locks a `std::sync::Mutex<HeatClient>`, runs the call and
  drops the lock **on the blocking thread** — never across an `.await`.
  rmcp runs each request as its own task, so parallel tool calls queue
  behind the lock and "one request at a time" survives.
- **`reqwest::blocking::Client` must not be *constructed* inside an async
  runtime** (reqwest 0.13): `Client::new` waits for its worker thread and
  panics with `Cannot drop a runtime in a context where blocking is not
  allowed`; the process dies before `initialize` and the client only sees
  `connection closed: initialize response`. Build it in plain `main()`
  before `Runtime::new()` (no `#[tokio::main]`) or inside
  `spawn_blocking` in tests. *Calling* the client from the blocking pool is
  fine anywhere; so is dropping it — it joins the worker thread, a short
  block, so let the long-lived owner do it rather than an async worker.
- Blocking file I/O goes through `spawn_blocking` the same way. A panic
  inside a blocking task comes back as a `JoinError` on that call — map it
  to a tool error. The mutex it held is poisoned; `PoisonError::into_inner`
  recovers it when the guarded state is still consistent (tokens and a
  timestamp: yes; a half-written buffer: no).
- A cancelled call (the hub drops the request) does not stop a blocking
  task: it runs to completion. Keep what a tool writes atomic and
  idempotent, and bound one call (at most N ids) so "to completion" stays
  short.

### Errors and annotations

- A failed tool is a *result*, not a transport failure: `Err(ToolError)`
  with `impl IntoCallToolResult for ToolError` (`fn
  into_call_tool_result(self) -> Result<CallToolResponse, ErrorData>`;
  `Ok(CallToolResult::error(vec![ContentBlock::text(message)]).into())`).
  The agent gets `isError: true` and the server lives on. No `unwrap` in a
  handler: `ToolError` covers the API, the disk, the arguments and
  `JoinError`.
- `message()` is written for the agent: what went wrong and what to do
  next — which variables to set, that the public tool still works, "wait"
  on a 429. Log the full error once at the tool boundary (`warn!`); never
  return response bodies that may echo credentials.
- `Parameters<T>` deserializes the arguments but does **not** validate them
  against the schema: check ranges and names in the handler and return an
  `Invalid` error before the first request. Arguments rmcp cannot
  deserialize (a wrong type) never reach the tool: rmcp answers them
  itself — a tool error (`isError: true`) reading `failed to deserialize
  parameters: …`, not a protocol error — so a client test asserts on the
  result, not on `Err`.
- A batch tool (many ids per call) classifies failures: an item's own 4xx
  is one row of the result; anything about the service as a whole — 5xx,
  429 after retries, network, credentials — aborts the call, or twenty ids
  become twenty logins against a sick service. Keep the classifier in step
  with the core's retry policy: what the core retries is systemic, and 429
  belongs to that set.
- Annotations follow the spec's defaults (`read_only_hint` false,
  `destructive_hint` true when not read-only, `idempotent_hint` false,
  `open_world_hint` true): a read-only tool says `read_only_hint = true,
  idempotent_hint = true`; a tool that writes local files says
  `read_only_hint = false, destructive_hint = false, idempotent_hint =
  true`. "Read-only on the remote API" does not make a tool read-only when
  it writes to disk.

### Testing

- In-memory transport, real server: `tokio::io::duplex(64 * 1024)` (tokio
  feature `io-util`), `handler.serve(server_end)` on a task and `()` as
  the client handler (`().serve(client_end)` via `ServiceExt`).
  `RunningService<RoleClient, _>` gives `call_tool(&self, ..)` (parallel
  calls with `join!`), `list_tools(None)`, `result.is_error`,
  `result.into_typed::<T>()` for `structuredContent`; `cancel(self)` ends
  the session.
- End to end: the real binary (`env!("CARGO_BIN_EXE_name")`) under the real
  client — `TokioChildProcess::new(command)` takes an owned
  `tokio::process::Command`, so `env()`/`env_remove()` before it moves in.
  This is the only test that catches a startup panic or a polluted stdout;
  strip the developer's real environment keys so a test never reaches the
  live service.
- Against a mock API assert request counts, not only shapes: they prove
  the lazy login, the skip of existing files, the abort after retries. A
  real throttle and backoff make the suite slow by design; a timing floor
  proves serialization (leave scheduling slack — a racing run finishes far
  sooner). `tokio::time::timeout` needs the `time` feature.

### rmcp 3.17 gotchas

- `CallToolResponse` is `rmcp::model::CallToolResponse`; the re-export in
  `handler::server::tool` is private.
- `#[tool_handler]` generates `async fn list_tools` with no `.await`
  inside → `clippy::unused_async_trait_impl` under `-D warnings`. An
  `#[expect(clippy::unused_async_trait_impl, reason = "generated by rmcp's
  tool_handler macro")]` placed *before* `#[tool_handler]` works: the macro
  re-emits the impl's attributes. A method you declare yourself is not
  generated.
- `CallToolRequestParams::new` takes `impl Into<Cow<'static, str>>`: pass
  `name.to_owned()`, not a borrowed `&str`.

---

## Ownership {#ownership}

### Lifetime decision tree

- Function borrows → `&T` / `&str` / `&[T]`; caller keeps ownership
- Struct stores beyond the call → own (`String`, `Vec<T>`); borrows in
  structs (`&'a T`) are for views/caches with a clear shorter scope
- Multiple owners, one thread → `Rc<T>`; across threads → `Arc<T>`
- Mutation shared → `Rc<RefCell<T>>` / `Arc<Mutex<T>>` — but first ask why
  the data isn't in one place (store, channel, or task-local)
- Avoid copying on return → `Cow<'a, str>` for mostly-borrowed-sometimes-owned

### Smart pointers quick table

| Type | Thread-safe | Use |
|---|---|---|
| `Box<T>` | — | Heap allocation, recursive types, trait objects |
| `Rc<T>` | no | Shared read-only within one thread |
| `Arc<T>` | yes | Shared handles (clone = refcount bump, cheap) |
| `Cow<'a, B>` | — | Borrow normally, allocate only when mutation needed |
| `Arc<Mutex<T>>` | yes | Shared mutation — keep critical sections tiny |

### Fighting the borrow checker productively

1. Read the error: it names the exact conflicting borrows and their spans.
2. Common real causes: returning a borrow of a temporary; mutating while
   iterating (collect keys first, or `retain`/`drain`); self-referential
   structs (redesign, or `ouroboros`-style crate — rare).
3. Legit escapes in order: reborrow (`&*x`), scope the mutable borrow, split
   fields into locals, then — last resort — `clone()` with a comment on why.

---

## Traits {#traits}

### Object safety

`dyn Trait` requires object-safe methods (no generics, no `Self: Sized`
returns, no returning `impl Trait`). Async methods break it — hence
`#[async_trait]`, which desugars to `-> Pin<Box<dyn Future>>` (one allocation
per call; irrelevant next to any I/O). Native async-fn-in-trait (AFIT) works
for static dispatch (`impl Trait` bound) but **not** for `dyn Trait`.

### Choosing bounds

```rust
fn parse_all<I: IntoIterator<Item = String>>(items: I) -> Vec<Title>  // generics: static, zero-cost
fn repo(&self) -> &Arc<dyn TaskRepository>                             // dyn: swappable, injectable
```

Rule: generics for algorithms/utilities; `dyn` for dependencies you swap in
tests or between environments.

### Send + Sync at boundaries

Anything awaited inside `tokio::spawn` must be `Send`. Local non-Send values
are fine on the current task — the requirement only bites at spawn points and
when storing in shared state (`Send + Sync`). Express it once at the boundary
(`Box<dyn Error + Send + Sync>`), don't sprinkle bounds.

---

## tokio {#tokio}

### Channels

| Channel | Pattern |
|---|---|
| `mpsc` | producer(s) → single consumer; backpressure via `capacity` |
| `oneshot` | single request → single reply |
| `broadcast` | fan-out to many subscribers (each gets a copy) |
| `watch` | latest-value-only, change notification |

Prefer channels over shared `Mutex<State>` for coordinating tasks — the
channel *is* the synchronization.

### Mutexes: std vs tokio

- `std::sync::Mutex` — fine for short critical sections **without** `.await`
  inside (use `parking_lot` for cheaper locks if profil says so)
- `tokio::sync::Mutex` — only when you must hold across an `.await`
- Holding a lock across `.await` is usually a design smell: shrink the
  section, copy data out, or restructure around a channel/task-owner

### Tasks

- `tokio::spawn` → `JoinHandle`; detached by default (handle dropped = task
  keeps running); `handle.abort()` for cancellation
- Errors: `JoinError` if panicked/aborted — unwrap the double Result
  (`spawn(...)).await` gives `Result<Result<T, E>, JoinError>`)
- `spawn_blocking` for CPU-bound/blocking FFI; keep the pool small, pass
  owned data in/out
- A `reqwest::blocking::Client` must not be **constructed** on a runtime
  thread (it panics): build it before the runtime starts or inside
  `spawn_blocking` — see [MCP servers](#mcp)
- `FuturesUnordered` / `JoinSet` for bounded fan-out with early exits

### Cancellation and time

- `.await` cancellation is implicit: futures are dropped at `select!` branch
  switches — keep branches cancel-safe (idempotent, no partial side effects)
- `tokio::time::timeout` wraps risky awaits: always bound external calls
- `CancellationToken` (tokio-util) is the clean shutdown signal: cancel in
  signal handler, `select!` on `token.cancelled()` in every loop

---

## sqlx {#sqlx}

> Deep PostgreSQL topics (schema design, advanced indexing, partitioning,
> JSONB patterns, full-text search, query performance, pooling) → load the
> `/postgresql-best-practices` skill (microsoft/postgres-skills, MIT; see the
> harness README for installation). This section covers the Rust side only.

### Pool

```rust
let pool = PgPoolOptions::new()
    .max_connections(5)
    .acquire_timeout(Duration::from_secs(5))  // covers container startup
    .connect(&url).await?;
```

`PgPool` is a cheap clone (Arc inside) — share it, never rebuild per request.

### Compile-time checked queries

```rust
sqlx::query!(r#"INSERT INTO tasks (...) VALUES ($1, $2)"#, ...)
let row = sqlx::query_as!(TaskRow, r#"SELECT id, title FROM tasks WHERE id = $1"#, id)
    .fetch_optional(&pool).await?;
```

Nullability overrides when inference can't know:
`SELECT status as "status!: text"`, `"col?"` for nullable. Enums/values cross
as `String` + `parse` on read, keeping domain crate sqlx-free.

### Offline workflow (.sqlx)

The macros need a live DB *or* a committed cache:

```bash
sqlx migrate run                # schema up to date
cargo sqlx prepare --workspace  # refresh .sqlx/ (COMMIT IT)
SQLX_OFFLINE=true cargo build   # builds without any DB (CI default)
cargo sqlx prepare --check --workspace   # CI guard: cache must match code
```

After *any* SQL or schema change: `prepare` + commit `.sqlx/` together with
the code, or CI fails the check step.

### Transactions

```rust
let mut tx = pool.begin().await?;
sqlx::query!("INSERT ...").execute(&mut *tx).await?;
sqlx::query!("UPDATE ...").execute(&mut *tx).await?;
tx.commit().await?;   // or drop for rollback
```

Keep transactions short; don't `.await` external calls inside.

### Migrations

`migrations/NNNN_name.sql`, forward-only; applied files never edited.
`sqlx::migrate!("../../migrations").run(&pool)` at startup keeps every
environment current. Dev reset (destroys dev data): `docker compose down -v`.

---

## lapin (RabbitMQ) {#lapin}

### Publishing with confirms

```rust
let channel = connection.create_channel().await?;
channel.confirm_select(ConfirmSelectOptions::default()).await?;
let confirmation = channel
    .basic_publish(
        "".into(),                          // default exchange
        routing_key.into(),                 // queue name as routing key
        BasicPublishOptions::default(),
        payload,
        BasicProperties::default().with_delivery_mode(2), // persistent
    ).await?                                // written
    .await?;                                // broker acked (PublisherConfirm)
if !confirmation.is_ack() { /* broker nacked */ }
```

**Declare queues before publishing**: a message routed to a missing queue is
silently dropped — declare all routing keys' queues at publisher startup
(idempotent).

### Consuming

- `basic_consume` → `Consumer: Stream<Item = Result<Delivery>>`; manual acks
  by default — ack **after** processing succeeds
- `basic_qos(50, ...)` before consume: without a prefetch limit the broker
  pushes the whole queue to the first consumer
- Broken message → `nack` with `requeue: false` (poison messages must not
  loop); transient failure → retry/requeue by design
- Container lifetime note: a `Consumer` tied to a dropped `Connection` ends
  the stream — keep the connection alive for the loop's lifetime

### Reconnect strategy

Simple and supervisor-friendly: retry with backoff at startup; on mid-run
connection loss, let the process exit and let the orchestrator restart it.
Auto-reconnect inside lapin is experimental — avoid for v1.

---

## redis {#redis}

```rust
let client = redis::Client::open(url)?;                  // no I/O
let conn = client.get_connection_manager().await?;       // connects; auto-reconnects
```

- `ConnectionManager` multiplexes; `clone()` shares the connection — pass
  clones around instead of locks
- Features: `tokio-comp` + `connection-manager`
- Prefer explicit `redis::cmd("INCR").arg(key).query_async::<i64>(&mut conn)`
  over trait-inferred methods when unsure of the exact async trait surface
  (it moved across 0.x → 1.x)
- After a connection error, one command fails while the manager reconnects
  in the background — retry once on connection-class errors

---

## tracing {#tracing}

```rust
tracing_subscriber::fmt()              // pretty in debug
    .with_env_filter(EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new("info")))
    .init();                           // exactly once per process; second call panics
// release: .json().flatten_event(true) for log aggregators

#[tracing::instrument(skip(self, payload), fields(task_id = %id))]
pub async fn process(&self, id: Uuid, payload: &Bytes) { ... }

tracing::info!(count, task_id = %event.task_id, "processed");
```

- Structured fields over message interpolation — `info!(user_id = %id, ...)`
- `instrument` on service methods; `TraceLayer` (tower-http) for HTTP spans
- Never log secrets: `SecretString` doesn't implement `Debug` output of the
  inner value — keep it that way
- OTLP export: opentelemetry-otlp + tracing-opentelemetry as an optional
  feature, enabled by `OTEL_EXPORTER_OTLP_ENDPOINT`; the OTel crate family
  renumbers majors frequently — verify pairing via docs before use

---

## Testing {#testing}

### testcontainers

```rust
async fn start_postgres() -> (DatabaseSettings, ContainerAsync<Postgres>) {
    let container = Postgres::default().start().await.unwrap();
    let port = container.get_host_port_ipv4(5432).await.unwrap();
    (settings_for(port), container)   // container must be returned and kept alive!
}
```

- Modules: `testcontainers-modules` features `postgres`, `redis`, `rabbitmq`
- Default credentials per module (postgres/postgres, guest/guest) — build
  URLs from the mapped port
- Mark such tests `#[ignore = "requires docker (testcontainers)"]`; CI runs
  `cargo test -- --ignored` (ubuntu runners have docker)

### serde/HTTP handler tests

`tower::ServiceExt::oneshot` against the real router with fakes injected:
status + JSON body assertions, no sockets. `http-body-util`'s `BodyExt` to
read response bodies.

### Property testing

`proptest` for parsers/invariants (round-trips, invariants over random
inputs); regular table tests for business rules. Don't property-test I/O.

---

## Tooling {#tooling}

| Tool | Use |
|---|---|
| `cargo watch -x check` / `bacon` | loop on save while developing |
| `cargo expand` | see what macros (derive, sqlx, async_trait) generate |
| `cargo tree -i <crate>` | why is this dependency here / duplicated |
| `cargo audit` / `cargo deny` | vulnerable / duplicated / licensed deps |
| `cargo outdated` | dependency freshness report |
| `criterion` | statistically honest benchmarks in `benches/` |
| `just` | task runner: setup/check/test-int/run as project entry points |
| `sqlx-cli` | migrations + `prepare`/offline cache |

### Lint table {#lints}

The table both templates carry — from
[BeautifulRust](https://github.com/morganlinton/BeautifulRust), plus
`unsafe_code = "forbid"`. `[lints.*]` for a single crate; in a workspace
`[workspace.lints.*]` at the root and `[lints] workspace = true` in each
member. Keep the project's own table if it has one; never swap it unasked.

```toml
[lints.rust]
unsafe_code = "forbid"
unsafe_op_in_unsafe_fn = "warn"
missing_debug_implementations = "warn"
missing_docs = "warn"
unreachable_pub = "warn"
rust_2018_idioms = { level = "warn", priority = -1 }

[lints.clippy]
all = { level = "warn", priority = -1 }
pedantic = { level = "warn", priority = -1 }
unwrap_used = "warn"
expect_used = "allow"
panic_in_result_fn = "warn"
missing_panics_doc = "warn"
missing_errors_doc = "warn"
missing_assert_message = "warn"
allow_attributes = "warn"
allow_attributes_without_reason = "warn"
undocumented_unsafe_blocks = "warn"
multiple_unsafe_ops_per_block = "warn"
fn_params_excessive_bools = "warn"
struct_excessive_bools = "warn"
clone_on_ref_ptr = "warn"
redundant_clone = "warn"
rc_buffer = "warn"
string_add = "warn"
wildcard_imports = "warn"
dbg_macro = "warn"
todo = "warn"
print_stdout = "warn"
print_stderr = "warn"
as_conversions = "warn"
cast_possible_truncation = "warn"
cast_sign_loss = "warn"
module_name_repetitions = "allow"
must_use_candidate = "allow"
module_inception = "allow"
enum_glob_use = "allow"
exhaustive_enums = "allow"
```

With `clippy.toml` next to the manifest: `max-fn-params-bools = 0`,
`allow-unwrap-in-tests = true`, `allow-print-in-tests = true`. The templates'
`Cargo.toml` carries the per-lint comments. A CLI keeps its `println!` under
one crate-level `#![expect(clippy::print_stdout, reason = "...")]`; a crate you
publish flips `exhaustive_enums` to `"warn"`. Suppress anything else with
`#[expect(clippy::<lint>, reason = "...")]` on the narrowest item — `#[allow]`
is itself a lint — and fix the cause where a fix is possible.

Benchmarks:

```rust
// benches/parse.rs  +  [[bench]] name = "parse" harness = false
fn bench_title(c: &mut Criterion) {
    c.bench_function("title/new", |b| b.iter(|| Title::new(black_box("x".into()))));
}
```

---

## Debugging {#debugging}

- `RUST_BACKTRACE=1` (or `full`) for panics; `RUST_LOG=debug,my_crate=trace`
  to zoom EnvFilter-based logs
- Panic in async: the task dies, the runtime lives — look for the JoinError
  or the missing `.await` on a JoinHandle
- Deadlock smells: lock held across `.await`; `block_on` inside async
  context (forbidden); blocking syscall in a worker thread (see
  `tokio-console` for task inspection)
- "cannot borrow as mutable" while iterating: the iterator borrows the
  collection — collect first, or use `retain`/`drain`/index loops over keys
- sqlx "mismatched types ... INT4 vs INT8": Postgres `SELECT 1` is i32;
  annotate or cast (`1::bigint`)
- Compile-time SQL errors: schema drift — `sqlx migrate run`, then
  `cargo sqlx prepare --workspace`
