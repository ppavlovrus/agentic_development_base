//! Environment-driven configuration (`APP__SECTION__KEY=...`, see .env.example).

use config::Config;
use secrecy::{ExposeSecret, SecretString};
use serde::Deserialize;

/// Process configuration assembled from `.env` and environment variables.
#[derive(Debug, Clone, Deserialize)]
pub struct Settings {
    /// HTTP bind address of the server binary.
    pub application: ApplicationSettings,
    /// PostgreSQL connection parameters.
    pub database: DatabaseSettings,
    /// Redis connection parameters.
    pub redis: RedisSettings,
    /// `RabbitMQ` connection parameters.
    pub rabbitmq: RabbitMqSettings,
}

/// Where and how the HTTP server listens.
#[derive(Debug, Clone, Deserialize)]
pub struct ApplicationSettings {
    /// Bind address, `APP__APPLICATION__HOST`, defaults to all interfaces.
    #[serde(default = "default_host")]
    pub host: String,
    /// Bind port, `APP__APPLICATION__PORT`, defaults to 8080.
    #[serde(default = "default_port")]
    pub port: u16,
}

/// PostgreSQL connection parameters.
#[derive(Debug, Clone, Deserialize)]
pub struct DatabaseSettings {
    /// Host of the PostgreSQL server.
    pub host: String,
    /// Port of the PostgreSQL server.
    pub port: u16,
    /// Login user.
    pub username: String,
    /// Login password, kept secret so it never reaches logs.
    pub password: SecretString,
    /// Database to connect to.
    pub database_name: String,
    /// Pool size cap, `APP__DATABASE__MAX_CONNECTIONS`, defaults to 5.
    #[serde(default = "default_max_connections")]
    pub max_connections: u32,
}

impl DatabaseSettings {
    /// Connection URL, also usable as sqlx-cli `DATABASE_URL`.
    pub fn connection_string(&self) -> SecretString {
        SecretString::from(format!(
            "postgres://{}:{}@{}:{}/{}",
            self.username,
            self.password.expose_secret(),
            self.host,
            self.port,
            self.database_name
        ))
    }
}

/// Redis connection parameters.
#[derive(Debug, Clone, Deserialize)]
pub struct RedisSettings {
    /// Host of the Redis server.
    pub host: String,
    /// Port, `APP__REDIS__PORT`, defaults to 6379.
    #[serde(default = "default_redis_port")]
    pub port: u16,
}

impl RedisSettings {
    /// Redis URL assembled from host and port (no credentials in this
    /// template).
    pub fn url(&self) -> String {
        format!("redis://{}:{}", self.host, self.port)
    }
}

/// `RabbitMQ` connection parameters.
#[derive(Debug, Clone, Deserialize)]
pub struct RabbitMqSettings {
    /// Host of the `RabbitMQ` broker.
    pub host: String,
    /// Port, `APP__RABBITMQ__PORT`, defaults to 5672.
    #[serde(default = "default_rabbit_port")]
    pub port: u16,
    /// Login user.
    pub username: String,
    /// Login password, kept secret so it never reaches logs.
    pub password: SecretString,
}

impl RabbitMqSettings {
    /// AMQP URL with the default vhost (`/`, percent-encoded).
    pub fn amqp_url(&self) -> SecretString {
        SecretString::from(format!(
            "amqp://{}:{}@{}:{}/%2f",
            self.username,
            self.password.expose_secret(),
            self.host,
            self.port
        ))
    }
}

impl Settings {
    /// Load settings from `.env` (if present) and the environment.
    /// Missing required keys produce a descriptive error — .env.example is
    /// the source of truth for what must be set.
    ///
    /// # Errors
    ///
    /// [`ConfigError`] when required variables are missing or a value
    /// cannot be parsed into its field type.
    pub fn load() -> Result<Self, ConfigError> {
        let _ = dotenvy::dotenv();
        let settings = Config::builder()
            .add_source(
                config::Environment::with_prefix("APP")
                    .separator("__")
                    .try_parsing(true),
            )
            .build()?
            .try_deserialize()?;
        Ok(settings)
    }
}

/// The environment did not yield a valid configuration: some required
/// variable is missing or one of the values failed to parse.
#[derive(Debug, thiserror::Error)]
#[error("invalid configuration: {0}")]
pub struct ConfigError(#[from] config::ConfigError);

fn default_host() -> String {
    "0.0.0.0".to_owned()
}

fn default_port() -> u16 {
    8080
}

fn default_max_connections() -> u32 {
    5
}

fn default_redis_port() -> u16 {
    6379
}

fn default_rabbit_port() -> u16 {
    5672
}
