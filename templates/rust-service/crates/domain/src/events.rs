//! Domain events shared between services and workers.

use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};
use uuid::Uuid;

/// Emitted when a task is created; consumed by background workers.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TaskCreated {
    /// Identifier of the persisted task the event is about.
    pub task_id: Uuid,
    /// Validated title of the task at creation time.
    pub title: String,
    /// When the task was created (UTC).
    pub occurred_at: DateTime<Utc>,
}

/// Routing keys for domain events. In this template they double as queue
/// names: publishers send via the default exchange straight to the queue.
pub mod routing_keys {
    /// Routing key (and queue name) for [`TaskCreated`] events.
    pub const TASK_CREATED: &str = "task.created";
}
