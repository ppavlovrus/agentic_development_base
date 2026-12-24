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

/// Everything an API call can fail with: transport failures, non-2xx
/// responses, exhausted authentication, and the pagination safety cap.
#[derive(Debug, thiserror::Error)]
pub enum ApiError {
    /// The request never got a usable HTTP response: DNS, connection,
    /// timeout, or body decoding failed.
    #[error("request to the API failed: {0}")]
    Request(#[from] reqwest::Error),
    /// The auth endpoint answered a login or refresh with a non-success
    /// status.
    #[error("auth failed (HTTP {status}) while {what}")]
    Auth {
        /// HTTP status the auth endpoint answered with.
        status: u16,
        /// Which step failed ("logging in", "refreshing the token").
        what: &'static str,
    },
    /// No token to attach, or a 401 survived the single refresh: the
    /// run cannot authenticate and ends.
    #[error("token rejected: a refresh did not restore access")]
    Unauthorized,
    /// A non-success, non-retried status from a data endpoint.
    #[error("HTTP {status} from {path}: {body}")]
    Http {
        /// HTTP status code of the response.
        status: u16,
        /// Request path, without the query string.
        path: String,
        /// First 300 characters of the response body, for diagnostics.
        body: String,
    },
    /// The pagination walk saw `MAX_PAGES` consecutive full pages —
    /// with a fixed page size this means the server ignores paging.
    #[error("pagination safety cap hit ({pages} full pages of {path})")]
    TooManyPages {
        /// The cap that was reached (always `MAX_PAGES`).
        pages: usize,
        /// Request path that was being walked.
        path: String,
    },
}

/// Result alias for everything in this module.
pub type ApiResult<T> = Result<T, ApiError>;

/// A skip/limit page for list endpoints without other parameters.
fn skip_limit(skip: u32, limit: u32) -> Vec<(&'static str, String)> {
    vec![("skip", skip.to_string()), ("limit", limit.to_string())]
}

/// The polite HTTP client: a base URL, the token pair from a single
/// login, and the timestamp that keeps requests at least `THROTTLE`
/// apart. Every request goes through the private helpers below, which
/// enforce the invariants from the module docs.
pub struct Client {
    http: reqwest::blocking::Client,
    base: String,
    access_token: Option<String>,
    refresh_token: Option<String>,
    last_request_at: Option<Instant>,
}

impl std::fmt::Debug for Client {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        // Tokens appear as present-or-not only: they must never be
        // printable via `{:?}` (and thus via logs).
        f.debug_struct("Client")
            .field("http", &self.http)
            .field("base", &self.base)
            .field(
                "access_token",
                &self.access_token.as_ref().map(|_| "[redacted]"),
            )
            .field(
                "refresh_token",
                &self.refresh_token.as_ref().map(|_| "[redacted]"),
            )
            .field("last_request_at", &self.last_request_at)
            .finish()
    }
}

/// Whether a request carries the bearer token. Required requests attach
/// it and get the single 401-driven refresh; public requests go out
/// bare and never refresh.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Auth {
    /// Public endpoint: no token attached, a 401 is a plain error.
    Public,
    /// Authenticated endpoint: attach the token, refresh once on 401.
    Required,
}

impl Client {
    /// Build a client for `base_url`; a trailing slash is trimmed so
    /// path concatenation stays predictable. No request is made here.
    ///
    /// # Errors
    ///
    /// Fails when the underlying HTTP client cannot be built (TLS
    /// backend or resolver initialization); [`ApiError::Request`]
    /// carries the cause.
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
    ///
    /// # Errors
    ///
    /// Fails when the token endpoint is unreachable or its body is not
    /// a token response ([`ApiError::Request`]), or it answers with a
    /// non-success status ([`ApiError::Auth`]). No retry is attempted.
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
            // checked_sub instead of the guarded `-`: a clock jump (the
            // instant is older than the throttle) must skip the sleep,
            // not panic.
            if let Some(wait) = THROTTLE.checked_sub(last.elapsed()) {
                thread::sleep(wait);
            }
        }
        self.last_request_at = Some(Instant::now());
    }

    /// GET with the politeness policy: [`Auth::Required`] attaches the
    /// bearer token and requires a login to exist.
    fn get(
        &mut self,
        path: &str,
        query: &[(&'static str, String)],
        auth: Auth,
    ) -> ApiResult<reqwest::blocking::Response> {
        let url = format!("{}{path}", self.base);
        let mut refreshed = false;
        let mut attempt: u32 = 1;
        loop {
            let token = match auth {
                Auth::Required => Some(self.access_token.clone().ok_or(ApiError::Unauthorized)?),
                Auth::Public => None,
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
            if status.as_u16() == 401 && auth == Auth::Required {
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
        auth: Auth,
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
        auth: Auth,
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
            // `usize` is at least `u32` wide on every supported target.
            if fetched < usize::try_from(page_size).expect("u32 fits into usize") {
                return Ok(items);
            }
            skip += page_size;
        }
    }

    /// Public items list; walks all pages.
    ///
    /// # Errors
    ///
    /// Fails when a page request fails after all its retries
    /// ([`ApiError::Request`], [`ApiError::Http`]) or the pagination
    /// safety cap is hit ([`ApiError::TooManyPages`]).
    pub fn items(&mut self) -> ApiResult<Vec<Item>> {
        self.get_all_pages("/api/v1/items", PAGE_ITEMS, skip_limit, Auth::Public)
    }

    /// One item by id (auth required).
    ///
    /// # Errors
    ///
    /// Fails when no login happened first ([`ApiError::Unauthorized`]),
    /// the API answers with a non-success status such as 404
    /// ([`ApiError::Http`]), or the body is not a valid item
    /// ([`ApiError::Request`]).
    pub fn item(&mut self, item_id: u64) -> ApiResult<Item> {
        self.get_json(&format!("/api/v1/items/{item_id}"), &[], Auth::Required)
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
