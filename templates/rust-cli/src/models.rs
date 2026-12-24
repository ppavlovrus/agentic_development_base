//! Wire models for the demo API.
//!
//! Only fields the app actually reads are typed; everything else the
//! API returns is preserved in an `extra` map via `#[serde(flatten)]`, so
//! records written to `data/` stay lossless when the API grows fields.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::Value;

/// One item from `GET /api/v1/items`.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Item {
    /// Server id; the merge key in the local index.
    pub item_id: u64,
    /// Human-readable title, as the API returns it.
    pub title: String,
    /// Every field the app does not interpret, kept verbatim so stored
    /// records survive API growth (see the module docs).
    #[serde(flatten)]
    pub extra: BTreeMap<String, Value>,
}

/// `POST /api/v1/auth/token` / `refresh` success: only the tokens matter
/// to the app; `user`, `expires_in` etc. land in `extra`. `Debug` is
/// written by hand: tokens are redacted, never printable via `{:?}`.
#[derive(Clone, Serialize, Deserialize)]
pub struct TokenResponse {
    /// Bearer token for the regular (authed) requests.
    pub access_token: String,
    /// Token for the single refresh call; swapped on every refresh.
    pub refresh_token: String,
    /// The rest of the response, preserved verbatim (see module docs).
    #[serde(flatten)]
    pub extra: BTreeMap<String, Value>,
}

impl std::fmt::Debug for TokenResponse {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        // Tokens never reach `{:?}` (and thus logs): only the redacted
        // placeholder and the preserved `extra` payload are shown.
        f.debug_struct("TokenResponse")
            .field("access_token", &"[redacted]")
            .field("refresh_token", &"[redacted]")
            .field("extra", &self.extra)
            .finish()
    }
}

/// `POST /api/v1/auth/token` body (plain JSON; switch to the `OAuth2`
/// form encoding if your API needs it).
#[derive(Serialize)]
pub struct LoginRequest<'a> {
    /// Credentials identifier the API authenticates.
    pub username: &'a str,
    /// Secret sent once per run at login; redacted in `Debug` output.
    pub password: &'a str,
}

impl std::fmt::Debug for LoginRequest<'_> {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        // The password must never be printable via `{:?}` (and thus via
        // logs); the username is an identifier, not a secret.
        f.debug_struct("LoginRequest")
            .field("username", &self.username)
            .field("password", &"[redacted]")
            .finish()
    }
}

/// `POST /api/v1/auth/refresh` body.
#[derive(Serialize)]
pub struct RefreshRequest<'a> {
    /// Token proving the refresh; swapped on every refresh. Redacted in
    /// `Debug` output.
    pub refresh_token: &'a str,
}

impl std::fmt::Debug for RefreshRequest<'_> {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        // The refresh token must never be printable via `{:?}`.
        f.debug_struct("RefreshRequest")
            .field("refresh_token", &"[redacted]")
            .finish()
    }
}
