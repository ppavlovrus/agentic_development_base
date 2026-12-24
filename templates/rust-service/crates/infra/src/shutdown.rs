//! Graceful shutdown signal handling for binaries.

/// Resolves on SIGINT (Ctrl-C) or SIGTERM (container stop).
///
/// # Panics
///
/// On Unix, panics if the SIGTERM handler cannot be installed. The tokio
/// docs treat this as impossible in practice (only signal-count exhaustion
/// could cause it), and there is no meaningful fallback — the process
/// would then only react to Ctrl-C.
pub async fn shutdown_signal() {
    let ctrl_c = tokio::signal::ctrl_c();
    #[cfg(unix)]
    {
        let mut sigterm = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())
            .expect("installing the SIGTERM handler cannot fail");
        tokio::select! {
            _ = ctrl_c => {},
            _ = sigterm.recv() => {},
        }
    }
    #[cfg(not(unix))]
    {
        let _ = ctrl_c.await;
    }
    tracing::info!("shutdown signal received");
}
