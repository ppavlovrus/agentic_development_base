//! Application-layer errors.

use domain::entities::TaskStatus;
use domain::error::{PublishError, RepositoryError, TaskError};
use uuid::Uuid;

/// Everything that can fail while executing a use case.
#[derive(Debug, thiserror::Error)]
pub enum TaskServiceError {
    /// No task exists under the requested id.
    #[error("task not found: {0}")]
    TaskNotFound(Uuid),
    /// Task input failed domain validation.
    #[error(transparent)]
    InvalidTask(#[from] TaskError),
    /// The requested status transition is illegal in the state machine.
    #[error("cannot move task from {from} to {to}")]
    InvalidTransition {
        /// Current status of the task.
        from: TaskStatus,
        /// Requested target status.
        to: TaskStatus,
    },
    /// The storage layer failed.
    #[error(transparent)]
    Storage(#[from] RepositoryError),
    /// The event broker rejected or lost the event.
    #[error(transparent)]
    Publishing(#[from] PublishError),
    /// Serialization or another internal invariant failed; details are in
    /// the payload.
    #[error("internal error: {0}")]
    Internal(String),
}
