//! Storage and messaging contracts.
//!
//! Traits only — implementations live in `infra`, use in `app`.

use async_trait::async_trait;
use chrono::{DateTime, Utc};
use uuid::Uuid;

use crate::entities::{Task, TaskStatus};
use crate::error::{PublishError, RepositoryError};

/// Persistence boundary for tasks.
///
/// Contract: implementations translate their native driver errors into
/// [`RepositoryError`] and never leak driver types through the trait.
#[async_trait]
pub trait TaskRepository: Send + Sync {
    /// Persist a new task.
    ///
    /// # Errors
    ///
    /// [`RepositoryError::Conflict`] when a task with the same id already
    /// exists; other [`RepositoryError`] variants on storage failure.
    async fn insert(&self, task: &Task) -> Result<(), RepositoryError>;

    /// Fetch a task by id.
    ///
    /// # Errors
    ///
    /// [`RepositoryError`] variants on storage failure; a missing id is
    /// `Ok(None)`, not an error.
    async fn find_by_id(&self, id: Uuid) -> Result<Option<Task>, RepositoryError>;

    /// List up to `limit` tasks, newest first.
    ///
    /// # Errors
    ///
    /// [`RepositoryError`] variants on storage failure.
    async fn list(&self, limit: u64) -> Result<Vec<Task>, RepositoryError>;

    /// Compare-and-set status transition: applies only when the stored
    /// status is still `from`; `RepositoryError::Conflict` otherwise.
    /// Guards against concurrent updates between read and write.
    ///
    /// # Errors
    ///
    /// [`RepositoryError::Conflict`] when the stored status differs from
    /// `from` or the task does not exist; other [`RepositoryError`]
    /// variants on storage failure.
    async fn update_status(
        &self,
        id: Uuid,
        from: TaskStatus,
        to: TaskStatus,
        now: DateTime<Utc>,
    ) -> Result<(), RepositoryError>;
}

/// Outbound messaging boundary: opaque payloads addressed by routing key.
///
/// Contract: implementations deliver at-least the semantics they document
/// (confirmed publish here) and translate broker failures into
/// [`PublishError`].
#[async_trait]
pub trait EventPublisher: Send + Sync {
    /// Publish `payload` to `routing_key`.
    ///
    /// # Errors
    ///
    /// [`PublishError`] when the broker did not accept or acknowledge the
    /// message.
    async fn publish(&self, routing_key: &str, payload: &[u8]) -> Result<(), PublishError>;
}
