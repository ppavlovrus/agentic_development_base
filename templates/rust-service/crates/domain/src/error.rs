//! Domain error types.

/// Errors caused by invalid task input or illegal state transitions.
#[derive(Debug, Clone, thiserror::Error, PartialEq, Eq)]
pub enum TaskError {
    /// The trimmed title is empty.
    #[error("title must not be empty")]
    EmptyTitle,
    /// The trimmed title exceeds the byte limit.
    #[error("title exceeds the limit of {limit} bytes (got {len})")]
    TitleTooLong {
        /// Actual title length in bytes after trimming.
        len: usize,
        /// Maximum allowed length in bytes ([`TITLE_MAX_BYTES`](crate::entities::TITLE_MAX_BYTES)).
        limit: usize,
    },
    /// A status value outside the known state machine was supplied.
    #[error("unknown task status: {0}")]
    UnknownStatus(String),
}

/// Storage access errors, deliberately free of driver-specific details:
/// implementations in `infra` translate their native errors into these.
#[derive(Debug, thiserror::Error)]
pub enum RepositoryError {
    /// The storage could not be reached or the operation failed on its side.
    #[error("storage unavailable: {0}")]
    Unavailable(String),
    /// The requested entity does not exist.
    #[error("entity not found: {0}")]
    NotFound(String),
    /// A concurrent writer already changed the data (lost compare-and-set race)
    /// or a uniqueness constraint was violated.
    #[error("conflict: {0}")]
    Conflict(String),
    /// Data read back from storage violates domain invariants.
    #[error("stored data is corrupted: {0}")]
    Corrupted(String),
}

/// Failed to hand a message to the broker.
#[derive(Debug, thiserror::Error)]
#[error("message broker unavailable: {0}")]
pub struct PublishError(
    /// Details of the broker-side failure as reported by the publisher.
    pub String,
);
