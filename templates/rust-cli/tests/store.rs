//! Store behavior on temp dirs (offline).

use std::collections::BTreeMap;
use std::path::PathBuf;

use app::models::Item;
use app::store::Store;

fn temp_dir(tag: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("app-template-test-{tag}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    // Intentionally not created: the store must handle a missing root
    // (first run on a fresh checkout).
    dir
}

fn item(id: u64, title: &str) -> Item {
    Item {
        item_id: id,
        title: title.to_owned(),
        extra: BTreeMap::new(),
    }
}

#[test]
fn save_items_merges_by_id_across_runs_and_leaves_no_tmp() {
    let dir = temp_dir("merge");
    let store = Store::new(&dir);

    store
        .save_items(&[item(1, "first"), item(2, "v1")])
        .expect("first save");
    store
        .save_items(&[item(2, "v2"), item(3, "third")])
        .expect("second save");

    let text = std::fs::read_to_string(dir.join("items.json")).expect("read index");
    let index: BTreeMap<u64, serde_json::Value> = serde_json::from_str(&text).expect("parse index");
    assert_eq!(index.len(), 3);
    assert_eq!(
        index
            .get(&2)
            .expect("item 2 present")
            .get("title")
            .and_then(|value| value.as_str()),
        Some("v2")
    );
    assert!(
        !dir.join("items.tmp").exists(),
        "atomic write cleans up its tmp file"
    );
    std::fs::remove_dir_all(&dir).expect("cleanup");
}

#[test]
fn save_items_fails_closed_on_a_corrupt_index() {
    let dir = temp_dir("corrupt");
    std::fs::create_dir_all(&dir).expect("create dir for the seeded file");
    std::fs::write(dir.join("items.json"), b"{not json").expect("seed corrupt index");
    let store = Store::new(&dir);
    let error = store
        .save_items(&[item(1, "x")])
        .expect_err("corrupt index must not be overwritten");
    assert!(
        error.to_string().contains("parse"),
        "error explains the parse failure: {error}"
    );
    std::fs::remove_dir_all(&dir).expect("cleanup");
}

#[test]
fn items_content_roundtrips_through_the_store() {
    let dir = temp_dir("content");
    let store = Store::new(&dir);
    let source = std::fs::read_to_string("tests/fixtures/items.json").expect("fixture");
    let items: Vec<Item> = serde_json::from_str(&source).expect("parse fixture");

    store.save_items(&items).expect("save");

    let stored = std::fs::read_to_string(dir.join("items.json")).expect("read back");
    let index: BTreeMap<u64, serde_json::Value> =
        serde_json::from_str(&stored).expect("parse index");
    assert_eq!(index.len(), items.len());
    for item in &items {
        let value = serde_json::to_value(item).expect("serialize source item");
        assert_eq!(
            index.get(&item.item_id),
            Some(&value),
            "item {item:?} roundtrips"
        );
    }
    std::fs::remove_dir_all(&dir).expect("cleanup");
}
