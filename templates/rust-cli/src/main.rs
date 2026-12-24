//! Binary surface: CLI parsing and dispatch. Everything else lives in the
//! library so integration tests can reach it.

use anyhow::Result;
use clap::{Parser, Subcommand};
use tracing_subscriber::EnvFilter;

use app::{commands, config};

#[derive(Debug, Parser)]
#[command(
    name = "app",
    version,
    about = "Template CLI: fetch items from a JSON REST API, politely"
)]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Debug, Subcommand)]
enum Command {
    /// Fetch every item and merge it into the local index (public)
    Items,
    /// Fetch one item by id (requires credentials)
    Show {
        /// Item id as used in the API
        item_id: u64,
    },
}

fn main() -> Result<()> {
    let filter = EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new("info"));
    // Logs go to stderr so warnings never interleave the result tables.
    tracing_subscriber::fmt()
        .with_writer(std::io::stderr)
        .with_env_filter(filter)
        .init();

    let cli = Cli::parse();
    let cfg = config::Config::load()?;

    match cli.command {
        Command::Items => commands::items(&cfg),
        Command::Show { item_id } => commands::show(&cfg, item_id),
    }
}
