//! Shared application state injected into handlers.

use std::fmt;
use std::sync::Arc;

use app::services::TaskService;
use infra::health::HealthProbe;

/// Injected dependencies of every handler: the task use cases and the
/// readiness probe. Cloned per request — both fields are cheap `Arc`
/// handles.
#[derive(Clone)]
pub struct AppState {
    /// Task use cases backed by the composition root's ports.
    pub tasks: Arc<TaskService>,
    /// Readiness probe over the real (or stubbed) dependencies.
    pub health: Arc<dyn HealthProbe>,
}

impl fmt::Debug for AppState {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        // The `HealthProbe` port is a trait object without Debug; names
        // only.
        f.debug_struct("AppState").finish_non_exhaustive()
    }
}
