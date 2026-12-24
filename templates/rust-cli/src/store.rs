//! Local file store under `data/` (gitignored): the app's output.
//!
//! Writes are atomic (tmp file + rename) so an interrupted run never
//! leaves a truncated file that a later incremental run would treat as
//! valid and skip.

use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

use anyhow::{Context, Result};
use serde_json::Value;

use crate::models::Item;

/// The local file store: `items.json` under `root`, merged by id across
/// runs, written atomically (see the module docs).
#[derive(Debug)]
pub struct Store {
    root: PathBuf,
}

impl Store {
    /// A store rooted at `root`; nothing touches the disk until the
    /// first write.
    pub fn new(root: impl Into<PathBuf>) -> Self {
        Self { root: root.into() }
    }

    fn items_path(&self) -> PathBuf {
        self.root.join("items.json")
    }

    /// Merge `items` into `data/items.json` keyed by `item_id` (upsert).
    /// Returns how many records the file holds afterwards. A corrupt
    /// existing index is an error, never a silent reset.
    ///
    /// # Errors
    ///
    /// Fails when the root directory cannot be created, the existing
    /// index cannot be read or is not valid JSON, an item cannot be
    /// serialized, or the atomic write (tmp file + rename) fails.
    pub fn save_items(&self, items: &[Item]) -> Result<usize> {
        // The index file lives directly in the root; other writers only
        // create their own subdirectories, so create the root here.
        fs::create_dir_all(&self.root)?;
        let mut index: BTreeMap<u64, Value> = match fs::read_to_string(self.items_path()) {
            Ok(text) => serde_json::from_str(&text)
                .with_context(|| format!("parse {}", self.items_path().display()))?,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => BTreeMap::new(),
            Err(e) => {
                return Err(e).with_context(|| format!("read {}", self.items_path().display()));
            }
        };
        for item in items {
            let value = serde_json::to_value(item)?;
            index.insert(item.item_id, value);
        }
        let text = serde_json::to_string_pretty(&index)?;
        write_atomic(&self.items_path(), text.as_bytes())?;
        Ok(index.len())
    }
}

/// Write via a tmp file in the same directory + rename, so readers see
/// either the old or the new complete file.
fn write_atomic(path: &Path, bytes: &[u8]) -> Result<()> {
    let tmp = path.with_extension("tmp");
    fs::write(&tmp, bytes).with_context(|| format!("write {}", tmp.display()))?;
    fs::rename(&tmp, path)
        .with_context(|| format!("rename {} -> {}", tmp.display(), path.display()))
}
