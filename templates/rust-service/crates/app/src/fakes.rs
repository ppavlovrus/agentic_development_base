//! Hand-written test doubles for the domain traits, reusable from any
//! crate's tests (`app::fakes`). No mocking framework needed.

use std::cmp::Reverse;
use std::sync::{Mutex, RwLock};

use async_trait::async_trait;
use chrono::{DateTime, Utc};
use domain::entities::{Task, TaskStatus};
use domain::error::{PublishError, RepositoryError};
use domain::repositories::{EventPublisher, TaskRepository};
use uuid::Uuid;

/// In-memory [`TaskRepository`]: append-only list, statuses updated in place.
#[derive(Debug)]
pub struct InMemoryTaskRepository {
    tasks: RwLock<Vec<Task>>,
}

impl InMemoryTaskRepository {
    /// Empty repository with no stored tasks.
    pub fn new() -> Self {
        Self {
            tasks: RwLock::new(Vec::new()),
        }
    }

    /// Point-in-time copy of stored tasks.
    ///
    /// # Panics
    ///
    /// Panics when the internal lock is poisoned (another thread panicked
    /// while holding it).
    pub fn snapshot(&self) -> Vec<Task> {
        self.tasks.read().expect("task lock poisoned").clone()
    }
}

impl Default for InMemoryTaskRepository {
    fn default() -> Self {
        Self::new()
    }
}

#[async_trait]
impl TaskRepository for InMemoryTaskRepository {
    async fn insert(&self, task: &Task) -> Result<(), RepositoryError> {
        let mut tasks = self.tasks.write().expect("task lock poisoned");
        if tasks.iter().any(|t| t.id == task.id) {
            return Err(RepositoryError::Conflict(format!(
                "task {} already exists",
                task.id
            )));
        }
        tasks.push(task.clone());
        Ok(())
    }

    async fn find_by_id(&self, id: Uuid) -> Result<Option<Task>, RepositoryError> {
        Ok(self
            .tasks
            .read()
            .expect("task lock poisoned")
            .iter()
            .find(|t| t.id == id)
            .cloned())
    }

    async fn list(&self, limit: u64) -> Result<Vec<Task>, RepositoryError> {
        // Same contract as the PostgreSQL repository: ordered by creation
        // time, newest first; an over-large limit means "no limit".
        let mut tasks = self.snapshot();
        tasks.sort_by_key(|task| Reverse(task.created_at));
        tasks.truncate(usize::try_from(limit).unwrap_or(usize::MAX));
        Ok(tasks)
    }

    async fn update_status(
        &self,
        id: Uuid,
        from: TaskStatus,
        to: TaskStatus,
        now: DateTime<Utc>,
    ) -> Result<(), RepositoryError> {
        let mut tasks = self.tasks.write().expect("task lock poisoned");
        let Some(task) = tasks.iter_mut().find(|t| t.id == id) else {
            return Err(RepositoryError::NotFound(format!("task {id}")));
        };
        if task.status != from {
            return Err(RepositoryError::Conflict(format!(
                "task {id} changed concurrently"
            )));
        }
        task.status = to;
        task.updated_at = now;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Building blocks for a stored task without going through the service.
    fn stored_task(status: TaskStatus) -> Task {
        Task {
            id: Uuid::now_v7(),
            title: domain::entities::Title::new("fake").expect("valid title"),
            status,
            created_at: Utc::now(),
            updated_at: Utc::now(),
        }
    }

    #[tokio::test]
    async fn update_status_is_compare_and_set() {
        let repo = InMemoryTaskRepository::new();
        let task = stored_task(TaskStatus::Todo);
        repo.insert(&task).await.expect("insert");

        repo.update_status(task.id, TaskStatus::Todo, TaskStatus::Doing, Utc::now())
            .await
            .expect("fresh status matches");

        // Stale `from` must conflict instead of overwriting.
        let err = repo
            .update_status(task.id, TaskStatus::Todo, TaskStatus::Doing, Utc::now())
            .await
            .expect_err("stale from");
        assert!(matches!(err, RepositoryError::Conflict(_)));
    }

    /// A stored task created at the given unix timestamp (seconds).
    fn stored_task_at(created_at: i64) -> Task {
        let mut task = stored_task(TaskStatus::Todo);
        task.created_at = DateTime::from_timestamp(created_at, 0).expect("valid timestamp");
        task
    }

    #[tokio::test]
    async fn list_is_newest_first_and_honours_the_limit() {
        let repo = InMemoryTaskRepository::new();
        let (oldest, middle, newest) = (
            stored_task_at(1_700_000_000),
            stored_task_at(1_700_000_001),
            stored_task_at(1_700_000_002),
        );
        // Inserted out of chronological order: the contract orders by
        // creation time, exactly as the PostgreSQL repository does.
        repo.insert(&oldest).await.expect("insert");
        repo.insert(&newest).await.expect("insert");
        repo.insert(&middle).await.expect("insert");

        let listed = repo.list(2).await.expect("list");

        let ids: Vec<_> = listed.iter().map(|task| task.id).collect();
        assert_eq!(ids, vec![newest.id, middle.id]);
    }
}

/// [`EventPublisher`] that records everything published for assertions.
#[derive(Debug, Default)]
pub struct CapturingPublisher {
    published: Mutex<Vec<(String, Vec<u8>)>>,
}

impl CapturingPublisher {
    /// Everything published so far, as `(routing key, payload)` pairs in
    /// publish order.
    ///
    /// # Panics
    ///
    /// Panics when the internal lock is poisoned (another thread panicked
    /// while holding it).
    pub fn published(&self) -> Vec<(String, Vec<u8>)> {
        self.published
            .lock()
            .expect("publisher lock poisoned")
            .clone()
    }
}

#[async_trait]
impl EventPublisher for CapturingPublisher {
    async fn publish(&self, routing_key: &str, payload: &[u8]) -> Result<(), PublishError> {
        self.published
            .lock()
            .expect("publisher lock poisoned")
            .push((routing_key.to_owned(), payload.to_vec()));
        Ok(())
    }
}
