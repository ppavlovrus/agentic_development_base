# AGENTS.md — контракт для AI-агентов

Шаблон production-сервиса на Rust: **axum + PostgreSQL (sqlx) + Redis + RabbitMQ**, Clean Architecture в cargo workspace из 5 крейтов. Сценарий использования: скопировал `templates/rust-service` в новый репо → переименовал под проект → разрабатываешь (агентом или сам). Этот контракт действует внутри проектов, созданных из шаблона.

## Карта репозитория

```
crates/domain    — чистая бизнес-логика: entities, трейты репозиториев, события, ошибки
crates/app       — use cases: сервисы, оркестрация над трейтами domain
crates/infra     — реализации трейтов: sqlx/redis/lapin; конфигурация, телеметрия
crates/server    — HTTP API (axum), composition root; миграции применяются на старте
crates/worker    — фоновые потребители RabbitMQ; composition root
migrations/      — sqlx-миграции (только вперёд)
.sqlx/           — offline-кэш compile-time SQL (коммитится!)
tools/harness/   — жёсткий слой: гейт PreToolUse, git-хук, правила контента (см. ниже)
skills/          — рецепты типовых задач (читай по необходимости, не всё сразу)
docker-compose.yml, .env.example, justfile, .github/workflows/ci.yml
```

Живой пример сквозного среза — **Task**: `migrations/0001_create_tasks.sql` → `domain/src/entities/task.rs` → `app/src/services/task_service.rs` → `infra/src/database/task_repository.rs` → `server/src/api/handlers.rs` → `worker/src/main.rs`. Не понимаешь, как что-то устроено — сначала смотри, как то же самое сделано для Task.

## Границы слоёв (проверяет компилятор, не честное слово)

- `domain` зависит только от uuid / chrono / serde / thiserror / async-trait. Импорт sqlx, redis, lapin или axum в domain **не скомпилируется** — это главное правило шаблона, не обходи его.
- Зависимости направлены только внутрь: `domain ← app`, `domain ← infra`, `app + infra ← server/worker`.
- `app` не знает о SQL, HTTP и AMQP — только трейты из domain.
- Бинарные крейты (server, worker) — тонкие composition roots: собрать зависимости, запустить, обработать graceful shutdown.

## Цикл проверки перед «готово»

```
cargo fmt --all
cargo clippy --workspace --all-targets --all-features -- -D warnings
cargo test --workspace --all-features   # юнит, офлайн
```

- `--all-features` обязательно: код за feature-флагами (`infra/otlp`) иначе не компилируется и не проверяется.

- Трогал SQL или миграции → `just sqlx-prepare` и закоммить обновлённый `.sqlx/` (иначе CI падает на `cargo sqlx prepare --check`).
- Трогал infra / интеграционные сценарии → `just test-int` (нужен запущенный docker).
- `just check` = fmt + clippy + unit; `just setup` поднимает .env, контейнеры и схему БД.

## Типовые задачи → рецепты в skills/

| Задача | Рецепт |
|---|---|
| Новая сущность (мигpация→domain→repo→сервис→endpoint→тесты) | `skills/add-entity.md` |
| Новый HTTP-endpoint | `skills/add-endpoint.md` |
| Новый consumer в worker | `skills/add-consumer.md` |
| SQL, миграции, `.sqlx` | `skills/sql-and-migrations.md` |
| Тесты: unit / integration / fakes | `skills/testing.md` |

## Жёсткий слой: правила, которые проверяет код

Инструкции (этот файл, скиллы) модель может проигнорировать; правила ниже проверяются механически на трёх уровнях — **хук агента** (отказ до выполнения действия) → **git-хук** `.githooks/commit-msg` → **CI** (job `harness`). Хук отклонил действие — **исправь действие по тексту отказа, не обходи хук** (обходы `--no-verify` и смена `core.hooksPath` сами блокируются гейтом; итог всё равно ловит CI).

- **Коммиты** — Conventional Commits, одна строка: `type(scope): описание`; типы: feat, fix, docs, style, refactor, perf, test, build, ci, chore, revert; `!` перед двоеточием = breaking change. Сообщение — ровно один `-m "..."` (heredoc, `-F`, второй `-m` отклоняются: текст должен быть виден проверкам).
- **Push**: force push запрещён (`--force-with-lease` в свою ветку — можно); прямые push в `main`/`master` запрещены — только через PR.
- **Контент добавляемых строк** (`tools/harness/rules.json` + оверлей проекта `rules.local.json`): приватные ключи и AWS-ключи — нигде; `dbg!` — нигде в `.rs`; `println!`/`eprintln!` — не в либовом коде крейтов (бинари `main.rs` могут). Проверяются **только новые строки** — легаси не мешает. `unwrap` здесь не дублируется: его ловит clippy.
- **Самопроверка**: `just harness-test` ( unittest гейта). Новое правило = запись в `rules.local.json` (`id`, `applies`, `pattern`, `rule`, `fix`; id не повторяет `rules.json`) + тест в `tools/harness/tests/test_local_rules.py`. Сам `tools/harness/` и конфиги хостов синхронизируются из `harness/` репо `agentic_development_base` (`harness/sync.py --target <проект>`) — локально их не править: следующая синхронизация перезапишет.
- Гейт подключён для ZCode (`.zcode/config.json`), Claude Code (`.claude/settings.json`) и Codex (`.codex/hooks.json`); нуждается в Python ≥ 3.10 (wrapper `tools/harness/gate` сам находит интерпретатор).

## Соглашения

- **Ошибки**: `thiserror` во всех библиотечных крейтах; `anyhow` — только в `main()` бинарей. `unwrap()` в либах запрещён (`clippy::unwrap_used = warn`, в CI `-D warnings`); в тестах — можно (clippy.toml: `allow-unwrap-in-tests`, действует внутри `#[test]`-функций — хелперам вне тестов возвращайте `Result`); `expect` с пояснением — разрешён везде.
- **Подавление линтов**: `#[allow]` запрещён; глушить линт только `#[expect(clippy::..., reason = "...")]` на самом узком месте. Таблица линтов — `[workspace.lints.*]` корневого `Cargo.toml`, пороги — `clippy.toml`.
- **Валидация на границах**: некорректные значения невыразимы — value-объекты с конструкторами в domain (`Title::new`), `parse` для строк извне (`TaskStatus::parse`); вход HTTP дополнительно проверяется serde-десериализацией.
- **Данные**: id — `Uuid::now_v7()`, время — `DateTime<Utc>`, в PostgreSQL — `TIMESTAMPTZ`; статусные перечисления в БД — TEXT + parse на чтении (domain не знает sqlx).
- **Секреты** — только через `secrecy::SecretString`; никогда не в логи и не в ошибки.
- **Миграции** — только вперёд; применённый файл не правится, добавляется новый.
- **SQL** — только compile-time макросы `sqlx::query!` / `query_as!` (offline-кэш `.sqlx` коммитится).
- **События** — JSON; routing key из `domain::events::routing_keys` он же имя очереди; новую очередь декларируй и в `RabbitEventPublisher::new`, и consumer получает её через `messaging::consumer_for`.
- **Новые зависимости** — только при реальной необходимости; версию фиксируй в `[workspace.dependencies]` корня.
- Комментарии в коде — на английском, императив; commit messages — Conventional Commits (см. «Жёсткий слой»).
- Осознанные упрощения помечай в коде комментарием `shortcut: <ограничение>, <когда наращивать>`.

## Известные упрощения (не чини молча — обсуди с владельцем)

- Публикация событий без outbox: при недоступном брокере после успешного INSERT событие теряется (`app/src/services/task_service.rs`).
- Reconnect-ретраи только на старте; потеря соединения в рантайме завершает процесс — рестартует супервизор (`infra/src/messaging.rs`).
- CORS fully permissive (`server/src/lib.rs`) — перед продом ограничить origins.
- OTLP-трейсинг — опциональная фича `infra/otlp`, по умолчанию выключена.

## Команды

`just` (список) · `just setup` · `just check` · `just test` · `just test-int` · `just harness-test` · `just hooks` · `just run` · `just run-worker` · `just migrate` · `just sqlx-prepare` · `just down`
