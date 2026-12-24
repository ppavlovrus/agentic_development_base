//! Dependency health checks for readiness probes.

use async_trait::async_trait;
use lapin::Connection;
use serde::Serialize;

use crate::cache::RedisClient;
use crate::database::DbPool;

/// Readiness contract: production code probes real dependencies, tests
/// provide stubs (the same dependency-inversion pattern as repositories).
#[async_trait]
pub trait HealthProbe: Send + Sync {
    /// Probe the dependencies and report reachability per dependency.
    /// Must return quickly (readiness probe timeouts are short).
    async fn check(&self) -> HealthReport;
}

/// Reachability of each dependency, serialized into the readiness response.
#[derive(Debug, Serialize)]
pub struct HealthReport {
    /// PostgreSQL accepted the probe query.
    pub postgres: bool,
    /// Redis answered `PING`.
    pub redis: bool,
    /// `RabbitMQ` connection reports itself connected.
    pub rabbit: bool,
}

impl HealthReport {
    /// Report where every dependency is reachable (used by test stubs).
    pub fn all_ok() -> Self {
        Self {
            postgres: true,
            redis: true,
            rabbit: true,
        }
    }

    /// Whether the service may serve traffic: every dependency is up.
    pub fn is_ready(&self) -> bool {
        self.postgres && self.redis && self.rabbit
    }
}

/// Probes PostgreSQL, Redis and `RabbitMQ` with their production clients.
#[derive(Debug)]
pub struct DependencyHealth {
    pool: DbPool,
    redis: RedisClient,
    rabbit: Connection,
}

impl DependencyHealth {
    /// Assemble probes over the already-established connections.
    pub fn new(pool: DbPool, redis: RedisClient, rabbit: Connection) -> Self {
        Self {
            pool,
            redis,
            rabbit,
        }
    }
}

#[async_trait]
impl HealthProbe for DependencyHealth {
    async fn check(&self) -> HealthReport {
        // Probes run concurrently so readiness latency is the slowest probe,
        // not their sum.
        let (postgres, redis) = tokio::join!(
            sqlx::query("SELECT 1").execute(&self.pool),
            self.redis.ping()
        );
        HealthReport {
            postgres: postgres.is_ok(),
            redis: redis.is_ok(),
            rabbit: self.rabbit.status().connected(),
        }
    }
}
