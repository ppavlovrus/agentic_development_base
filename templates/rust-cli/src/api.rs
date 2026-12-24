//! The only module that talks HTTP. The demo endpoints target a
//! placeholder API (`api.example.com`); replace paths and models with
//! your real API — the politeness core below stays as is.
//!
//! Politeness invariants (see AGENTS.md): fully sequential requests, a
//! global >=400 ms pause between any two requests, a 30 s timeout, at
//! most three attempts on 5xx/429/network errors with a 1 s / 2 s
//! backoff, exactly one token refresh per failing request on 401. 4xx
//! is never retried — the 401-driven refresh is the single exception.

use std::thread;
use std::time::{Duration, Instant};

use serde::de::DeserializeOwned;

use crate::models::{Item, LoginRequest, RefreshRequest, TokenResponse};

/// Pause between any two requests (request start to request start).
const THROTTLE: Duration = Duration::from_millis(400);
/// Per-request timeout.
const TIMEOUT: Duration = Duration::from_secs(30);
/// Total attempts per request on 5xx/429/network errors.
const ATTEMPTS: u32 = 3;
/// Backoff before the first retry (doubles for the second).
const RETRY_BACKOFF: Duration = Duration::from_secs(1);
/// Page size for list endpoints.
const PAGE_ITEMS: u32 = 100;
/// Safety cap against a server bug that always returns full pages.
const MAX_PAGES: usize = 100;

#[derive(Debug, thiserror::Error)]
pub enum ApiError {
    #[error("request to the API failed: {0}")]
    Request(#[from] reqwest::Error),
    #[error("auth failed (HTTP {status}) while {what}")]
    Auth { status: u16, what: &'static str },
    #[error("token rejected: a refresh did not restore access")]
    Unauthorized,
    #[error("HTTP {status} from {path}: {body}")]
    Http {
        status: u16,
        path: String,
        body: String,
    },
    #[error("pagination safety cap hit ({pages} full pages of {path})")]
    TooManyPages { pages: usize, path: String },
}

pub type ApiResult<T> = Result<T, ApiError>;

/// A skip/limit page for list endpoints without other parameters.
fn skip_limit(skip: u32, limit: u32) -> Vec<(&'static str, String)> {
    vec![("skip", skip.to_string()), ("limit", limit.to_string())]
}

pub struct Client {
    http: reqwest::blocking::Client,
    base: String,
    access_token: Option<String>,
    refresh_token: Option<String>,
    last_request_at: Option<Instant>,
}

impl Client {
    pub fn new(base_url: &str) -> ApiResult<Self> {
        let http = reqwest::blocking::Client::builder()
            .timeout(TIMEOUT)
            // Rename together with the crate: an honest UA names the tool.
            .user_agent(concat!("app/", env!("CARGO_PKG_VERSION")))
            .build()?;
        Ok(Self {
            http,
            base: base_url.trim_end_matches('/').to_owned(),
            access_token: None,
            refresh_token: None,
            last_request_at: None,
        })
    }

    /// One login per run: fetch and keep both tokens in memory only.
    /// Login and refresh are single-shot on purpose: failing auth is
    /// loud, not retried (a transient 5xx here ends the run).
    pub fn login(&mut self, email: &str, password: &str) -> ApiResult<()> {
        self.throttle();
        let response = self
            .http
            .post(format!("{}/api/v1/auth/token", self.base))
            .json(&LoginRequest {
                username: email,
                password,
            })
            .send()?;
        let status = response.status();
        if !status.is_success() {
            return Err(ApiError::Auth {
                status: status.as_u16(),
                what: "logging in",
            });
        }
        let tokens: TokenResponse = response.json()?;
        self.access_token = Some(tokens.access_token);
        self.refresh_token = Some(tokens.refresh_token);
        Ok(())
    }

    /// Exchange the refresh token; called at most once per failing request.
    fn refresh_access(&mut self) -> ApiResult<()> {
        let Some(refresh) = self.refresh_token.clone() else {
            return Err(ApiError::Unauthorized);
        };
        self.throttle();
        let response = self
            .http
            .post(format!("{}/api/v1/auth/refresh", self.base))
            .json(&RefreshRequest {
                refresh_token: &refresh,
            })
            .send()?;
        let status = response.status();
        if !status.is_success() {
            return Err(ApiError::Auth {
                status: status.as_u16(),
                what: "refreshing the token",
            });
        }
        let tokens: TokenResponse = response.json()?;
        self.access_token = Some(tokens.access_token);
        self.refresh_token = Some(tokens.refresh_token);
        Ok(())
    }

    /// Pause until THROTTLE has passed since the previous request.
    fn throttle(&mut self) {
        if let Some(last) = self.last_request_at {
            let elapsed = last.elapsed();
            if elapsed < THROTTLE {
                thread::sleep(THROTTLE - elapsed);
            }
        }
        self.last_request_at = Some(Instant::now());
    }

    /// GET with the politeness policy: `auth` attaches the bearer token
    /// and requires a login to exist.
    fn get(
        &mut self,
        path: &str,
        query: &[(&'static str, String)],
        auth: bool,
    ) -> ApiResult<reqwest::blocking::Response> {
        let url = format!("{}{path}", self.base);
        let mut refreshed = false;
        let mut attempt: u32 = 1;
        loop {
            let token = if auth {
                Some(self.access_token.clone().ok_or(ApiError::Unauthorized)?)
            } else {
                None
            };
            self.throttle();
            let mut request = self.http.get(&url).query(query);
            if let Some(token) = &token {
                request = request.bearer_auth(token);
            }
            let response = match request.send() {
                Ok(response) => response,
                Err(error) => {
                    if attempt >= ATTEMPTS {
                        return Err(ApiError::Request(error));
                    }
                    attempt += 1;
                    tracing::warn!(attempt, path, error = %error, "network error, backing off");
                    thread::sleep(RETRY_BACKOFF * (attempt - 1));
                    continue;
                }
            };
            let status = response.status();
            if status.as_u16() == 401 && auth {
                if refreshed {
                    return Err(ApiError::Unauthorized);
                }
                refreshed = true;
                self.refresh_access()?;
                continue;
            }
            if status.is_server_error() || status.as_u16() == 429 {
                if attempt >= ATTEMPTS {
                    return Err(ApiError::Http {
                        status: status.as_u16(),
                        path: path.to_owned(),
                        body: error_body(response),
                    });
                }
                attempt += 1;
                // shortcut: fixed 1s/2s backoff, no Retry-After parsing —
                // the 400 ms throttle makes hitting 429 unlikely at all.
                tracing::warn!(
                    attempt,
                    status = status.as_u16(),
                    path,
                    "server error, backing off"
                );
                thread::sleep(RETRY_BACKOFF * (attempt - 1));
                continue;
            }
            if !status.is_success() {
                return Err(ApiError::Http {
                    status: status.as_u16(),
                    path: path.to_owned(),
                    body: error_body(response),
                });
            }
            return Ok(response);
        }
    }

    fn get_json<T: DeserializeOwned>(
        &mut self,
        path: &str,
        query: &[(&'static str, String)],
        auth: bool,
    ) -> ApiResult<T> {
        let response = self.get(path, query, auth)?;
        Ok(response.json()?)
    }

    /// Walk a paginated list endpoint until a short page arrives.
    fn get_all_pages<T: DeserializeOwned>(
        &mut self,
        path: &str,
        page_size: u32,
        build_query: impl Fn(u32, u32) -> Vec<(&'static str, String)>,
        auth: bool,
    ) -> ApiResult<Vec<T>> {
        let mut items = Vec::new();
        let mut skip: u32 = 0;
        let mut pages = 0usize;
        loop {
            pages += 1;
            if pages > MAX_PAGES {
                return Err(ApiError::TooManyPages {
                    pages: MAX_PAGES,
                    path: path.to_owned(),
                });
            }
            let page: Vec<T> = self.get_json(path, &build_query(skip, page_size), auth)?;
            let fetched = page.len();
            items.extend(page);
            if fetched < page_size as usize {
                return Ok(items);
            }
            skip += page_size;
        }
    }

    /// Public items list; walks all pages.
    pub fn items(&mut self) -> ApiResult<Vec<Item>> {
        self.get_all_pages("/api/v1/items", PAGE_ITEMS, skip_limit, false)
    }

    /// One item by id (auth required).
    pub fn item(&mut self, item_id: u64) -> ApiResult<Item> {
        self.get_json(&format!("/api/v1/items/{item_id}"), &[], true)
    }
}

/// Short error body for diagnostics (4xx/5xx bodies are small JSON).
fn error_body(response: reqwest::blocking::Response) -> String {
    response
        .text()
        .unwrap_or_default()
        .chars()
        .take(300)
        .collect()
}
