//! Politeness invariants of the HTTP layer, verified offline against a
//! hand-rolled local mock server (`std::net` only, no new dependencies).
//! The retry and throttle sleeps are real (1 s / 2 s backoff, 400 ms
//! gaps), so this suite takes several seconds.

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::{Arc, Mutex};

use app::api::{ApiError, Client};

fn response(status_line: &str, body: &str) -> String {
    format!(
        "HTTP/1.1 {status_line}\r\nContent-Type: application/json\r\n\
         Content-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    )
}

fn ok(body: &str) -> String {
    response("200 OK", body)
}

/// Where the request headers end (index just past the blank line).
fn header_end(buf: &[u8]) -> Option<usize> {
    buf.windows(4)
        .position(|window| window == b"\r\n\r\n")
        .map(|position| position + 4)
}

fn content_length(headers: &[u8]) -> usize {
    let text = String::from_utf8_lossy(headers).to_ascii_lowercase();
    text.lines()
        .find_map(|line| line.strip_prefix("content-length:"))
        .and_then(|value| value.trim().parse().ok())
        .unwrap_or(0)
}

/// One raw request (headers + body), read until complete.
fn read_request(stream: &mut TcpStream) -> String {
    let mut buf = Vec::new();
    let mut chunk = [0u8; 256];
    loop {
        if let Some(end) = header_end(&buf)
            && buf.len() - end >= content_length(&buf[..end])
        {
            return String::from_utf8_lossy(&buf).into_owned();
        }
        let read = stream.read(&mut chunk).unwrap_or(0);
        if read == 0 {
            return String::from_utf8_lossy(&buf).into_owned();
        }
        buf.extend_from_slice(&chunk[..read]);
    }
}

/// Serve one canned response per connection, recording each raw request;
/// the thread exits after the last response. Each response closes the
/// connection, so one connection carries exactly one request.
fn mock_server(responses: Vec<String>) -> (String, Arc<Mutex<Vec<String>>>) {
    let listener = TcpListener::bind("127.0.0.1:0").expect("bind an ephemeral local port");
    let port = listener
        .local_addr()
        .expect("read the local address")
        .port();
    let requests: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));
    let recorded = Arc::clone(&requests);
    std::thread::spawn(move || {
        for canned in responses {
            let Ok((mut stream, _)) = listener.accept() else {
                break;
            };
            let raw = read_request(&mut stream);
            recorded.lock().expect("requests mutex").push(raw);
            let _ = stream.write_all(canned.as_bytes());
            let _ = stream.flush();
        }
    });
    (format!("http://127.0.0.1:{port}"), requests)
}

fn tokens(access: &str, refresh: &str) -> String {
    ok(&format!(
        "{{\"access_token\":\"{access}\",\"refresh_token\":\"{refresh}\"}}"
    ))
}

#[test]
fn server_errors_are_retried_up_to_three_attempts() {
    let (base, requests) = mock_server(vec![
        response("502 Bad Gateway", "{}"),
        response("502 Bad Gateway", "{}"),
        ok("[]"),
    ]);
    let mut client = Client::new(&base).expect("client builds");

    let items = client.items().expect("the third attempt succeeds");

    assert!(items.is_empty());
    assert_eq!(requests.lock().expect("mutex").len(), 3);
}

#[test]
fn client_errors_are_never_retried() {
    let (base, requests) = mock_server(vec![
        response("404 Not Found", "{\"detail\":\"nope\"}"),
        ok("[]"), // must never be served
    ]);
    let mut client = Client::new(&base).expect("client builds");

    let error = client.items().expect_err("404 surfaces immediately");

    assert!(matches!(error, ApiError::Http { status: 404, .. }));
    assert_eq!(requests.lock().expect("mutex").len(), 1);
}

#[test]
fn a_401_triggers_exactly_one_refresh_and_a_retry_with_the_new_token() {
    let (base, requests) = mock_server(vec![
        tokens("first-access", "first-refresh"),
        response("401 Unauthorized", "{\"detail\":\"expired\"}"),
        tokens("second-access", "second-refresh"),
        ok("{\"item_id\":9,\"title\":\"demo\"}"),
    ]);
    let mut client = Client::new(&base).expect("client builds");
    client
        .login("user@example.com", "pw")
        .expect("mock login succeeds");

    let item = client.item(9).expect("the retry after refresh succeeds");

    assert_eq!(item.item_id, 9);
    let requests = requests.lock().expect("mutex");
    assert_eq!(requests.len(), 4);
    assert!(
        requests[2].contains("/api/v1/auth/refresh"),
        "the third call is the refresh"
    );
    assert!(
        requests[2].contains("first-refresh"),
        "the refresh carries the old refresh token"
    );
    assert!(
        requests[3].contains("/api/v1/items/9"),
        "the retried request repeats the original path"
    );
    assert!(
        requests[3].contains("Bearer second-access"),
        "the retried request carries the new access token"
    );
}

#[test]
fn a_second_401_after_the_refresh_surfaces_unauthorized() {
    let (base, requests) = mock_server(vec![
        tokens("first-access", "first-refresh"),
        response("401 Unauthorized", "{}"),
        tokens("second-access", "second-refresh"),
        response("401 Unauthorized", "{}"),
    ]);
    let mut client = Client::new(&base).expect("client builds");
    client
        .login("user@example.com", "pw")
        .expect("mock login succeeds");

    let error = client.item(9).expect_err("a second 401 ends the request");

    assert!(matches!(error, ApiError::Unauthorized));
    assert_eq!(requests.lock().expect("mutex").len(), 4);
}

#[test]
fn pagination_walks_full_pages_and_stops_on_a_short_one() {
    // PAGE_ITEMS is 100: a full first page forces a second request,
    // a short second page ends the walk.
    let page = |ids: std::ops::Range<u64>| {
        let items: Vec<String> = ids
            .map(|id| format!("{{\"item_id\":{id},\"title\":\"item {id}\"}}"))
            .collect();
        ok(&format!("[{}]", items.join(",")))
    };
    let (base, requests) = mock_server(vec![page(0..100), page(100..102)]);
    let mut client = Client::new(&base).expect("client builds");

    let items = client.items().expect("both pages parse");

    assert_eq!(items.len(), 102);
    assert_eq!(items[101].item_id, 101, "the last short-page item arrives");
    let requests = requests.lock().expect("mutex");
    assert_eq!(requests.len(), 2, "the short page ends the walk");
    assert!(requests[0].contains("skip=0&limit=100"));
    assert!(
        requests[1].contains("skip=100&limit=100"),
        "the second page starts where the first ended"
    );
    // MAX_PAGES (100 full pages, ~40 s of real throttle) deliberately has
    // no honest offline test at this size; it is a two-line guard in
    // get_all_pages.
}
