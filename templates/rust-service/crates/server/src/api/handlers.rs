//! Task endpoints.

use axum::Json;
use axum::extract::{Path, Query, State};
use axum::http::StatusCode;
use chrono::{DateTime, Utc};
use domain::entities::{Task, TaskStatus};
use serde::{Deserialize, Serialize};
use uuid::Uuid;

use crate::api::error::ApiError;
use crate::state::AppState;

/// Payload of `POST /api/tasks`.
#[derive(Debug, Deserialize)]
pub struct CreateTaskRequest {
    /// Raw task title; validated by the domain.
    pub title: String,
}

/// Task as serialized into API responses.
#[derive(Debug, Serialize)]
pub struct TaskResponse {
    /// Stable task identifier.
    pub id: Uuid,
    /// Validated title.
    pub title: String,
    /// Status in its lowercase wire form (`todo`/`doing`/`done`).
    pub status: String,
    /// Creation timestamp (UTC, RFC 3339).
    pub created_at: DateTime<Utc>,
    /// Last mutation timestamp (UTC, RFC 3339).
    pub updated_at: DateTime<Utc>,
}

impl From<Task> for TaskResponse {
    fn from(task: Task) -> Self {
        Self {
            id: task.id,
            title: task.title.as_str().to_owned(),
            status: task.status.to_string(),
            created_at: task.created_at,
            updated_at: task.updated_at,
        }
    }
}

/// Query parameters of `GET /api/tasks`.
#[derive(Debug, Deserialize)]
pub struct ListTasksQuery {
    /// Maximum number of tasks to return; defaults to 50.
    pub limit: Option<u64>,
}

/// Payload of `PATCH /api/tasks/{id}/status`.
#[derive(Debug, Deserialize)]
pub struct UpdateTaskStatusRequest {
    /// Target status in its lowercase wire form.
    pub status: String,
}

/// `POST /api/tasks`: create a task with a validated title.
///
/// # Errors
///
/// [`ApiError::Validation`] for an invalid title; other [`ApiError`]
/// variants per the `From<TaskServiceError>` conversion.
pub async fn create_task(
    State(state): State<AppState>,
    Json(request): Json<CreateTaskRequest>,
) -> Result<(StatusCode, Json<TaskResponse>), ApiError> {
    let task = state.tasks.create_task(request.title).await?;
    Ok((StatusCode::CREATED, Json(TaskResponse::from(task))))
}

/// `GET /api/tasks/{id}`: fetch one task.
///
/// # Errors
///
/// [`ApiError::NotFound`] when the id is unknown; other [`ApiError`]
/// variants per the `From<TaskServiceError>` conversion.
pub async fn get_task(
    State(state): State<AppState>,
    Path(id): Path<Uuid>,
) -> Result<Json<TaskResponse>, ApiError> {
    let task = state.tasks.get_task(id).await?;
    Ok(Json(TaskResponse::from(task)))
}

/// `GET /api/tasks`: list tasks newest first.
///
/// # Errors
///
/// [`ApiError`] variants per the `From<TaskServiceError>` conversion.
pub async fn list_tasks(
    State(state): State<AppState>,
    Query(query): Query<ListTasksQuery>,
) -> Result<Json<Vec<TaskResponse>>, ApiError> {
    let tasks = state.tasks.list_tasks(query.limit.unwrap_or(50)).await?;
    Ok(Json(tasks.into_iter().map(TaskResponse::from).collect()))
}

/// `PATCH /api/tasks/{id}/status`: move a task forward in the state
/// machine.
///
/// # Errors
///
/// [`ApiError::Validation`] for an unknown status value,
/// [`ApiError::Conflict`] for an illegal transition or a lost
/// compare-and-set race; other [`ApiError`] variants per
/// the `From<TaskServiceError>` conversion.
pub async fn update_task_status(
    State(state): State<AppState>,
    Path(id): Path<Uuid>,
    Json(request): Json<UpdateTaskStatusRequest>,
) -> Result<Json<TaskResponse>, ApiError> {
    let status =
        TaskStatus::parse(&request.status).map_err(|e| ApiError::Validation(e.to_string()))?;
    let task = state.tasks.update_task_status(id, status).await?;
    Ok(Json(TaskResponse::from(task)))
}
