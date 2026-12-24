//! Task entity and its value objects.

use chrono::{DateTime, Utc};
use uuid::Uuid;

use crate::error::TaskError;

use super::TaskStatus;

/// Upper bound for a task title, in bytes.
pub const TITLE_MAX_BYTES: usize = 200;

/// Non-empty, trimmed and bounded task title.
/// Invalid titles are unrepresentable: build one through [`Title::new`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Title(String);

impl Title {
    /// Validates raw input and builds a [`Title`]: trims surrounding
    /// whitespace, then applies the non-empty and length invariants.
    ///
    /// # Errors
    ///
    /// - [`TaskError::EmptyTitle`] when the trimmed input is empty.
    /// - [`TaskError::TitleTooLong`] when the trimmed input is longer than
    ///   [`TITLE_MAX_BYTES`].
    pub fn new(raw: &str) -> Result<Self, TaskError> {
        let trimmed = raw.trim();
        if trimmed.is_empty() {
            return Err(TaskError::EmptyTitle);
        }
        if trimmed.len() > TITLE_MAX_BYTES {
            return Err(TaskError::TitleTooLong {
                len: trimmed.len(),
                limit: TITLE_MAX_BYTES,
            });
        }
        Ok(Self(trimmed.to_owned()))
    }

    /// The validated title text.
    pub fn as_str(&self) -> &str {
        &self.0
    }
}

/// A task. Invariants are enforced by constructors and service methods;
/// values coming back from storage are re-validated on mapping.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Task {
    /// Stable identifier (`UUIDv7`, time-ordered so indexes stay friendly).
    pub id: Uuid,
    /// Validated title.
    pub title: Title,
    /// Lifecycle position in the `todo -> doing -> done` state machine.
    pub status: TaskStatus,
    /// Creation timestamp (UTC).
    pub created_at: DateTime<Utc>,
    /// Last successful mutation timestamp (UTC).
    pub updated_at: DateTime<Utc>,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn title_trims_surrounding_whitespace() {
        let title = Title::new("  write docs  ").expect("valid title");
        assert_eq!(title.as_str(), "write docs");
    }

    #[test]
    fn title_rejects_whitespace_only_input() {
        let err = Title::new("   ").expect_err("whitespace-only is invalid");
        assert_eq!(err, TaskError::EmptyTitle);
    }

    #[test]
    fn title_rejects_input_over_limit() {
        let long = "a".repeat(TITLE_MAX_BYTES + 1);
        let err = Title::new(&long).expect_err("too long");
        assert_eq!(
            err,
            TaskError::TitleTooLong {
                len: TITLE_MAX_BYTES + 1,
                limit: TITLE_MAX_BYTES
            }
        );
    }
}
