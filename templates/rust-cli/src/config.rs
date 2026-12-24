//! Configuration: the process environment on top of an optional `.env`
//! file in the current directory. Real environment variables win, so CI
//! and cron can override a local `.env` without editing it.
//!
//! Credentials exist only as env values: they never go into the repo
//! (`.env` is gitignored, `.env.example` documents the keys) and are
//! never logged. Rename the `APP_` prefix together with the crate when
//! adopting the template (one grep finds every use).

use std::collections::HashMap;
use std::path::PathBuf;

use anyhow::{Context, Result};

/// Keys the app understands. Deliberately no `RUST_LOG` here: this
/// parser feeds only these keys, so a `RUST_LOG` line in `.env` is
/// ignored — tracing-subscriber reads it from the process environment.
const KEYS: &[&str] = &["APP_BASE_URL", "APP_DATA_DIR", "APP_EMAIL", "APP_PASSWORD"];

/// Placeholder pointing nowhere on purpose: a real project sets its API.
const DEFAULT_BASE_URL: &str = "https://api.example.com";
const DEFAULT_DATA_DIR: &str = "data";

/// Settings the whole run agrees on, assembled once from `.env` and the
/// process environment. `Debug` is written by hand: the password is
/// redacted, never printable via `{:?}`.
#[derive(Clone)]
pub struct Config {
    /// API root the client talks to (`APP_BASE_URL`).
    pub base_url: String,
    /// Login email (`APP_EMAIL`), when credentials are configured.
    pub email: Option<String>,
    /// Login password (`APP_PASSWORD`); redacted in `Debug` output.
    pub password: Option<String>,
    /// Directory the store writes to (`APP_DATA_DIR`).
    pub data_dir: PathBuf,
}

impl std::fmt::Debug for Config {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        // The password appears as present-or-not only: it must never be
        // printable via `{:?}` (and thus via logs).
        f.debug_struct("Config")
            .field("base_url", &self.base_url)
            .field("email", &self.email)
            .field("password", &self.password.as_ref().map(|_| "[redacted]"))
            .field("data_dir", &self.data_dir)
            .finish()
    }
}

impl Config {
    /// Load from the process environment plus `.env` in the current
    /// directory (a missing `.env` is normal).
    ///
    /// # Errors
    ///
    /// Fails only when a `.env` exists but cannot be read (permissions,
    /// invalid UTF-8); absent keys fall back to defaults either way.
    pub fn load() -> Result<Self> {
        let file_vars = match std::fs::read_to_string(".env") {
            Ok(text) => parse_env_file(&text),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Vec::new(),
            Err(e) => return Err(e).context("read .env"),
        };
        Ok(Self::from_sources(file_vars, |key| std::env::var(key).ok()))
    }

    /// Compose config from a parsed `.env` and an environment lookup —
    /// separated from `load` so tests need no disk or process env.
    pub fn from_sources(
        file_vars: Vec<(String, String)>,
        lookup: impl Fn(&str) -> Option<String>,
    ) -> Self {
        let mut vars: HashMap<String, String> = file_vars.into_iter().collect();
        for &key in KEYS {
            if let Some(value) = lookup(key) {
                vars.insert(key.to_owned(), value);
            }
        }
        Self {
            base_url: vars
                .get("APP_BASE_URL")
                .cloned()
                .unwrap_or_else(|| DEFAULT_BASE_URL.to_owned()),
            email: vars.get("APP_EMAIL").cloned(),
            // shortcut: plaintext Option<String>, not secrecy::SecretString —
            // used once per run for a login POST and never logged; revisit if
            // the binary ever keeps credentials alive longer.
            password: vars.get("APP_PASSWORD").cloned(),
            data_dir: PathBuf::from(
                vars.get("APP_DATA_DIR")
                    .cloned()
                    .unwrap_or_else(|| DEFAULT_DATA_DIR.to_owned()),
            ),
        }
    }
}

/// Parse a `.env` file: `KEY=VALUE` lines, `#` comments, values may carry
/// one matching pair of surrounding quotes. A value runs to the end of
/// the line: inline `# note` comments are part of the value (unlike some
/// dotenv implementations). Hand-rolled on purpose — ~20 lines beat a
/// new dependency.
pub fn parse_env_file(text: &str) -> Vec<(String, String)> {
    text.lines()
        .filter_map(|line| {
            let line = line.trim();
            if line.is_empty() || line.starts_with('#') {
                return None;
            }
            let (key, value) = line.split_once('=')?;
            let key = key.trim();
            if key.is_empty() {
                return None;
            }
            Some((key.to_owned(), strip_quotes(value.trim())))
        })
        .collect()
}

/// Remove one matching pair of surrounding quotes, if present.
fn strip_quotes(value: &str) -> String {
    let quoted = |q: char| value.starts_with(q) && value.ends_with(q) && value.len() >= 2;
    if quoted('"') || quoted('\'') {
        value[1..value.len() - 1].to_owned()
    } else {
        value.to_owned()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_env_file_reads_pairs_comments_and_quotes() {
        let text = concat!(
            "# comment\n",
            "APP_EMAIL=a@b.c\n",
            "APP_PASSWORD=\"pass word\"\n",
            "\n",
            "APP_DATA_DIR='data dir'\n",
            "BROKEN LINE\n",
            "EMPTY=\n"
        );
        let vars = parse_env_file(text);
        let get = |key: &str| vars.iter().find(|(k, _)| k == key).map(|(_, v)| v.clone());
        assert_eq!(get("APP_EMAIL"), Some("a@b.c".to_owned()));
        assert_eq!(get("APP_PASSWORD"), Some("pass word".to_owned()));
        assert_eq!(get("APP_DATA_DIR"), Some("data dir".to_owned()));
        assert_eq!(get("EMPTY"), Some(String::new()));
        assert_eq!(get("BROKEN"), None, "a line without '=' is skipped");
    }

    #[test]
    fn parse_env_file_keeps_equals_inside_values_and_inner_quotes() {
        let vars = parse_env_file("A=x=y\nB=\"a\"b\"c\"");
        assert_eq!(vars[0], ("A".to_owned(), "x=y".to_owned()));
        // Only a matching outer pair is stripped; inner quotes stay.
        assert_eq!(vars[1], ("B".to_owned(), "a\"b\"c".to_owned()));
    }

    #[test]
    fn from_sources_env_wins_and_defaults_apply() {
        let cfg = Config::from_sources(
            vec![
                ("APP_EMAIL".to_owned(), "file@example.com".to_owned()),
                ("APP_BASE_URL".to_owned(), "https://file.example".to_owned()),
            ],
            |key| (key == "APP_EMAIL").then(|| "env@example.com".to_owned()),
        );
        assert_eq!(cfg.email.as_deref(), Some("env@example.com"));
        assert_eq!(cfg.base_url, "https://file.example");
        assert_eq!(cfg.data_dir, PathBuf::from("data"));
        assert!(cfg.password.is_none());
    }
}
