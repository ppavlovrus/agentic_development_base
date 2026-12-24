//! Subcommand implementations: call the API, store results, print
//! human-readable output. Printing lives here — this is the CLI edge.

use anyhow::{Context, Result};

use crate::api::Client;
use crate::config::Config;
use crate::store::Store;

/// Login with the configured credentials; authed commands call this once
/// at their start.
fn login(cfg: &Config, client: &mut Client, for_what: &str) -> Result<()> {
    let email = cfg.email.clone().with_context(|| {
        format!("{for_what} needs credentials: set APP_EMAIL (see .env.example)")
    })?;
    let password = cfg.password.clone().with_context(|| {
        format!("{for_what} needs credentials: set APP_PASSWORD (see .env.example)")
    })?;
    client.login(&email, &password).context("login to the API")
}

/// `items`: a public list call, merged into the local index and printed.
///
/// # Errors
///
/// Fails when the API client cannot be built, the paginated list fails
/// after all its retries, or the fetched items cannot be saved to the
/// local index.
pub fn items(cfg: &Config) -> Result<()> {
    let mut client = Client::new(&cfg.base_url)?;
    let items = client.items()?;
    let store = Store::new(cfg.data_dir.clone());
    let stored = store.save_items(&items)?;
    println!(
        "Fetched {} item(s), {} now in the local index",
        items.len(),
        stored
    );
    for item in &items {
        println!("  [{}] {}", item.item_id, item.title);
    }
    Ok(())
}

/// `show`: one item in depth — the authed path, also merged into the
/// index so later `items` runs see it.
///
/// # Errors
///
/// Fails when credentials are not configured, the login or the fetch
/// fails, or the item cannot be merged into the local index.
pub fn show(cfg: &Config, item_id: u64) -> Result<()> {
    let mut client = Client::new(&cfg.base_url)?;
    login(cfg, &mut client, "the show command")?;

    let item = client
        .item(item_id)
        .with_context(|| format!("fetch item {item_id}"))?;

    let store = Store::new(cfg.data_dir.clone());
    store.save_items(std::slice::from_ref(&item))?;

    println!("#{} {}", item.item_id, item.title);
    for (key, value) in &item.extra {
        println!("  {key}: {value}");
    }
    println!("  merged into {}/items.json", cfg.data_dir.display());
    Ok(())
}
