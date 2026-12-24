//! Wire models against synthetic fixtures (offline, fixtures only).

use std::collections::BTreeMap;

use app::models::{Item, LoginRequest, RefreshRequest, TokenResponse};

fn fixture(name: &str) -> String {
    std::fs::read_to_string(format!("tests/fixtures/{name}")).expect("fixture is committed")
}

#[test]
fn items_fixture_deserializes_and_keeps_unknown_fields() {
    let items: Vec<Item> = serde_json::from_str(&fixture("items.json")).expect("valid items");
    assert_eq!(items.len(), 3);
    let first = &items[0];
    assert!(first.item_id > 0);
    assert!(!first.title.is_empty());
    // Fields the app does not interpret must survive (lossless storage).
    assert!(first.extra.contains_key("updated_at"));
    assert!(first.extra.contains_key("tags"));
}

#[test]
fn items_fixture_roundtrip_preserves_everything() {
    let items: Vec<Item> = serde_json::from_str(&fixture("items.json")).expect("valid items");
    for item in &items {
        let json = serde_json::to_value(item).expect("serialize");
        let back: Item = serde_json::from_value(json).expect("deserialize back");
        assert_eq!(back.item_id, item.item_id);
        assert_eq!(back.title, item.title);
        assert_eq!(back.extra.len(), item.extra.len());
    }
}

#[test]
fn token_fixture_keeps_user_payload_in_extra() {
    let token: TokenResponse = serde_json::from_str(&fixture("token.json")).expect("valid token");
    assert_eq!(token.access_token, "fixture-access-token");
    assert!(token.extra.contains_key("user"));
    assert!(token.extra.contains_key("expires_in"));
}

#[test]
fn secret_bearing_models_debug_output_is_redacted() {
    let token = TokenResponse {
        access_token: "secret-access".to_owned(),
        refresh_token: "secret-refresh".to_owned(),
        extra: BTreeMap::new(),
    };
    let cases = [
        ("TokenResponse", format!("{token:?}")),
        (
            "LoginRequest",
            format!(
                "{:?}",
                LoginRequest {
                    username: "user",
                    password: "secret-password"
                }
            ),
        ),
        (
            "RefreshRequest",
            format!(
                "{:?}",
                RefreshRequest {
                    refresh_token: "secret-refresh"
                }
            ),
        ),
    ];
    for (model, debug) in cases {
        for secret in ["secret-access", "secret-refresh", "secret-password"] {
            assert!(
                !debug.contains(secret),
                "{model} leaks {secret} via Debug: {debug}"
            );
        }
    }
}
