//! PostgreSQL connection management and repository implementations.

pub mod task_repository;

use std::time::Duration;

use secrecy::ExposeSecret;
use sqlx::postgres::{PgPool, PgPoolOptions};

use crate::config::DatabaseSettings;

/// Shared PostgreSQL connection pool handed to repositories and health
/// probes.
pub type DbPool = PgPool;

/// Connect a pool with sane acquisition timeout (5s covers container startup).
///
/// # Errors
///
/// [`sqlx::Error`] when the connection string is invalid or the server
/// cannot be reached.
pub async fn connect_pool(settings: &DatabaseSettings) -> Result<PgPool, sqlx::Error> {
    PgPoolOptions::new()
        .max_connections(settings.max_connections)
        .acquire_timeout(Duration::from_secs(5))
        .connect(settings.connection_string().expose_secret())
        .await
}

/// Apply pending migrations from the workspace-level `migrations/` directory.
/// Called by every binary at startup so the schema is always current.
///
/// # Errors
///
/// [`sqlx::migrate::MigrateError`] when migration files are invalid or a
/// migration fails against the database.
pub async fn run_migrations(pool: &PgPool) -> Result<(), sqlx::migrate::MigrateError> {
    sqlx::migrate!("../../migrations").run(pool).await
}
