use crate::Backend;
use serde_json::json;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use tauri::http::{header, Method, Request, Response};

const CHUNK: u64 = 4 * 1024 * 1024;

fn limits(range: Option<&str>, size: u64) -> Option<(u64, u64)> {
    let last = size.checked_sub(1)?;
    let (start, end) = match range {
        None => (0, last),
        Some(raw) => {
            let (left, right) = raw.strip_prefix("bytes=")?.split_once('-')?;
            if left.is_empty() {
                let count: u64 = right.parse().ok()?;
                if count == 0 {
                    return None;
                }
                (size.saturating_sub(count), last)
            } else {
                let start: u64 = left.parse().ok()?;
                let end = if right.is_empty() {
                    last
                } else {
                    right.parse::<u64>().ok()?.min(last)
                };
                (start, end)
            }
        }
    };
    (start <= end && start < size).then(|| (start, end.min(start.saturating_add(CHUNK - 1))))
}

pub fn respond(state: &Backend, id: u64, req: &Request<Vec<u8>>) -> Response<Vec<u8>> {
    let empty = |code| Response::builder().status(code).body(Vec::new()).unwrap();
    if req.method() != Method::GET && req.method() != Method::HEAD {
        return empty(405);
    }
    let Ok(details) = state.request("video_source", json!({"id":id})) else {
        return empty(404);
    };
    let Some(path) = details["path"].as_str() else {
        return empty(404);
    };
    let Ok(mut file) = File::open(path) else {
        return empty(404);
    };
    let Ok(info) = file.metadata() else {
        return empty(404);
    };
    let size = info.len();
    if !info.is_file() || Some(size) != details["bytes"].as_u64() {
        return empty(409);
    }
    let range = req
        .headers()
        .get(header::RANGE)
        .and_then(|v| v.to_str().ok());
    let mime = details["mime"]
        .as_str()
        .unwrap_or("application/octet-stream");
    let builder = Response::builder()
        .header(header::ACCEPT_RANGES, "bytes")
        .header(header::CONTENT_TYPE, mime)
        .header(header::CACHE_CONTROL, "no-store");
    if req.method() == Method::HEAD && range.is_none() {
        return builder
            .status(200)
            .header(header::CONTENT_LENGTH, size)
            .body(Vec::new())
            .unwrap();
    }
    let Some((start, end)) = limits(range, size) else {
        return builder
            .status(416)
            .header(header::CONTENT_RANGE, format!("bytes */{size}"))
            .body(Vec::new())
            .unwrap();
    };
    let length = end - start + 1;
    let mut data = Vec::new();
    if req.method() != Method::HEAD
        && (file.seek(SeekFrom::Start(start)).is_err()
            || file.take(length).read_to_end(&mut data).is_err()
            || data.len() as u64 != length)
    {
        return empty(409);
    }
    let builder = builder.header(header::CONTENT_LENGTH, length);
    if range.is_some() || length < size {
        builder
            .status(206)
            .header(header::CONTENT_RANGE, format!("bytes {start}-{end}/{size}"))
            .body(data)
            .unwrap()
    } else {
        builder.status(200).body(data).unwrap()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn bounded_ranges() {
        assert_eq!(limits(Some("bytes=12-19"), 30), Some((12, 19)));
        assert_eq!(limits(Some("bytes=-4"), 30), Some((26, 29)));
        assert_eq!(limits(Some("bytes=1-"), 10_000_000), Some((1, CHUNK)));
        assert_eq!(limits(Some("bytes=22-21"), 60), None);
        assert_eq!(limits(Some("bytes=0-1,3-5"), 60), None);
        assert_eq!(limits(Some("bytes=30-"), 30), None);
    }
}
