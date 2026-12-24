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
    pub item_id: u64,
    pub title: String,
    #[serde(flatten)]
    pub extra: BTreeMap<String, Value>,
}

/// `POST /api/v1/auth/token` / `refresh` success: only the tokens matter
/// to the app; `user`, `expires_in` etc. land in `extra`. No `Debug`:
/// tokens must never be printable via `{:?}`.
#[derive(Clone, Serialize, Deserialize)]
pub struct TokenResponse {
    pub access_token: String,
    pub refresh_token: String,
    #[serde(flatten)]
    pub extra: BTreeMap<String, Value>,
}

/// `POST /api/v1/auth/token` body (plain JSON; switch to the OAuth2 form
/// encoding if your API needs it).
#[derive(Serialize)]
pub struct LoginRequest<'a> {
    pub username: &'a str,
    pub password: &'a str,
}

/// `POST /api/v1/auth/refresh` body.
#[derive(Serialize)]
pub struct RefreshRequest<'a> {
    pub refresh_token: &'a str,
}
