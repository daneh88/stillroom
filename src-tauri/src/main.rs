#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
mod movie;
use serde_json::{json, Value};
use std::fs::{self, File};
use std::io::{BufRead, BufReader, Write};
#[cfg(windows)]
use std::os::windows::process::CommandExt;
use std::path::PathBuf;
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::mpsc::{self, Receiver};
use std::sync::{Arc, Mutex};
use tauri::{AppHandle, Emitter, Manager, State};
use tauri_plugin_dialog::DialogExt;

const METHODS: &[&str] = &[
    "status",
    "import",
    "phone_start",
    "phone_status",
    "phone_stop",
    "video_source",
    "remove_root",
    "rescan",
    "pause",
    "resume",
    "photos",
    "timeline_index",
    "timeline_items",
    "set_photo_flag",
    "correct_photo_dates",
    "set_stack_pick",
    "photo",
    "folders",
    "albums",
    "create_album",
    "update_album",
    "delete_album",
    "album_add",
    "album_remove",
    "library_backup",
    "library_restore",
    "apply_restore",
    "cancel_prepared_restore",
    "backup_info",
    "album_export",
    "storage_status",
    "ocr_status",
    "ocr_configure",
    "duplicates",
    "keep_both",
    "recycle",
    "bulk_exact_preview",
    "bulk_exact_recycle",
    "tags",
    "people",
    "person_faces",
    "set_person_cover",
    "hidden_people",
    "set_person_hidden",
    "recently_accepted",
    "accepted_batch_items",
    "undo_face_acceptance",
    "photo_people",
    "correct_photo_face",
    "add_manual_face",
    "face_suggestions",
    "rescan_unnamed_faces",
    "review_face_suggestion",
    "match_suggestion_summary",
    "mark_match_suggestions_seen",
    "preview_match_batch",
    "accept_match_batch",
    "name_person",
    "merge_people",
    "split_face",
    "map_points",
    "places_summary",
    "place_search",
    "set_location",
    "map_labels",
    "memories",
    "hide_memory",
];

struct Process {
    child: Child,
    input: ChildStdin,
    replies: Receiver<Value>,
    sequence: u64,
}
struct Backend {
    data: PathBuf,
    resources: PathBuf,
    app: AppHandle,
    process: Mutex<Option<Process>>,
}
impl Backend {
    fn launch(&self) -> Result<Process, String> {
        let engine = self.resources.join("engine").join("stillroom-engine.exe");
        let models = self.resources.join("models");
        let mut cmd = Command::new(&engine);
        cmd.arg("--events")
            .arg("--data-dir")
            .arg(&self.data)
            .arg("--models-dir")
            .arg(models);
        cmd.stdin(Stdio::piped()).stdout(Stdio::piped());
        let log = File::create(self.data.join("engine.log")).map_err(|e| e.to_string())?;
        cmd.stderr(log);
        #[cfg(windows)]
        cmd.creation_flags(0x08000000);
        let mut child = cmd.spawn().map_err(|e| {
            format!(
                "Could not start the photo engine at {}: {e}",
                engine.display()
            )
        })?;
        let input = child
            .stdin
            .take()
            .ok_or("Could not open the engine input")?;
        let output = child
            .stdout
            .take()
            .ok_or("Could not open the engine output")?;
        let replies = read_worker_output(output, self.app.clone());
        Ok(Process {
            child,
            input,
            replies,
            sequence: 0,
        })
    }
    fn request(&self, method: &str, params: Value) -> Result<Value, String> {
        if !METHODS.contains(&method) {
            return Err("Unknown library operation".into());
        }
        let mut slot = self
            .process
            .lock()
            .map_err(|_| "Library process lock failed")?;
        if slot.is_none() {
            *slot = Some(self.launch()?);
        }
        let process = slot.as_mut().unwrap();
        process.sequence += 1;
        let id = process.sequence;
        let encoded = json!({"id":id,"method":method,"params":params});
        let reply = writeln!(process.input, "{encoded}")
            .and_then(|_| process.input.flush())
            .ok()
            .and_then(|_| process.replies.recv().ok());
        let Some(reply) = reply else {
            if let Some(mut p) = slot.take() {
                let _ = p.child.kill();
                let _ = p.child.wait();
            }
            return Err("The photo engine stopped. Check the library status and try again. Details are in engine.log in the application data folder.".into());
        };
        if reply["id"] != id {
            return Err("The photo engine returned an unexpected request identifier".into());
        }
        if let Some(err) = reply.get("error").filter(|v| !v.is_null()) {
            return Err(err
                .as_str()
                .map(str::to_owned)
                .unwrap_or_else(|| err.to_string()));
        }
        Ok(reply["result"].clone())
    }
}
fn read_worker_output(output: ChildStdout, app: AppHandle) -> Receiver<Value> {
    let (send, receive) = mpsc::channel();
    std::thread::spawn(move || {
        for line in BufReader::new(output).lines().map_while(Result::ok) {
            let Ok(message) = serde_json::from_str::<Value>(&line) else {
                break;
            };
            if message.get("event").and_then(Value::as_str) == Some("library-changed") {
                if let Some(payload) = message.get("payload") {
                    let _ = app.emit("library-changed", payload);
                }
            } else if send.send(message).is_err() {
                break;
            }
        }
    });
    receive
}
#[tauri::command]
async fn api(
    state: State<'_, Arc<Backend>>,
    method: String,
    params: Value,
) -> Result<Value, String> {
    let state = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || state.request(&method, params))
        .await
        .map_err(|e| e.to_string())?
}
#[tauri::command]
async fn pick_folder(app: AppHandle) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        app.dialog()
            .file()
            .blocking_pick_folder()
            .map(|p| {
                p.into_path()
                    .map(|p| p.to_string_lossy().into_owned())
                    .map_err(|e| e.to_string())
            })
            .transpose()
    })
    .await
    .map_err(|e| e.to_string())?
}
#[tauri::command]
async fn reveal_photo(state: State<'_, Arc<Backend>>, id: u64) -> Result<(), String> {
    let backend = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let photo = backend.request("photo", json!({"id":id}))?;
        let path = photo["path"].as_str().ok_or("Missing original file path")?;
        if !std::path::Path::new(path).is_file() {
            return Err("The original is unavailable. Reconnect its drive and rescan.".to_owned());
        }
        #[cfg(windows)]
        {
            if path.contains('"') {
                return Err("Invalid original file path".into());
            }
            Command::new("explorer.exe")
                .raw_arg(format!("/select,\"{path}\""))
                .spawn()
                .map_err(|e| e.to_string())?;
        }
        Ok(())
    })
    .await
    .map_err(|e| e.to_string())?
}
/// Applies the Windows 11 Mica backdrop in the app's light or dark theme.
/// Returns "mica" when the material is active, otherwise an empty string so
/// the page keeps its opaque background (Windows 10).
#[tauri::command]
fn window_material(window: tauri::WebviewWindow, dark: bool) -> String {
    #[cfg(windows)]
    {
        use tauri::window::{Effect, EffectsBuilder};
        if windows_version::OsVersion::current().build >= 22000 {
            let effect = if dark {
                Effect::MicaDark
            } else {
                Effect::MicaLight
            };
            if window
                .set_effects(EffectsBuilder::new().effect(effect).build())
                .is_ok()
            {
                return "mica".into();
            }
        }
    }
    let _ = (window, dark);
    String::new()
}
fn media_path(raw: &str) -> Option<(&'static str, u64)> {
    let clean = raw
        .trim_start_matches('/')
        .replace("%2F", "/")
        .replace("%2f", "/");
    let (kind, number) = clean.split_once('/')?;
    let dir = match kind {
        "thumb" => "thumbs",
        "preview" => "previews",
        "face" => "faces",
        "video" => "video",
        _ => return None,
    };
    if number.len() > 19 || number.is_empty() || !number.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    let id = number.parse().ok()?;
    if id == 0 {
        None
    } else {
        Some((dir, id))
    }
}
fn main() {
    let mut context = tauri::generate_context!();
    // A separate catalogue has its own single-instance lock. The normal user's
    // library can keep processing while another isolated profile is opened.
    if let Some(path) = std::env::var_os("STILLROOM_DATA_DIR").map(PathBuf::from) {
        if fs::create_dir_all(&path).is_ok() {
            if let Ok(canonical) = path.canonicalize() {
                let primary = std::env::var_os("LOCALAPPDATA").and_then(|dir| {
                    PathBuf::from(dir)
                        .join(&context.config().identifier)
                        .canonicalize()
                        .ok()
                });
                if primary.as_ref() != Some(&canonical) {
                    use std::hash::{DefaultHasher, Hash, Hasher};
                    let mut hasher = DefaultHasher::new();
                    canonical.to_string_lossy().to_lowercase().hash(&mut hasher);
                    context
                        .config_mut()
                        .identifier
                        .push_str(&format!(".p{:016x}", hasher.finish()));
                }
            }
        }
    }
    let builder = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(w) = app.get_webview_window("main") {
                let _ = w.unminimize();
                let _ = w.set_focus();
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            let data = std::env::var_os("STILLROOM_DATA_DIR")
                .map(PathBuf::from)
                .unwrap_or(app.path().app_local_data_dir()?);
            fs::create_dir_all(&data)?;
            app.manage(Arc::new(Backend {
                data,
                resources: app.path().resource_dir()?,
                app: app.handle().clone(),
                process: Mutex::new(None),
            }));
            Ok(())
        })
        .register_asynchronous_uri_scheme_protocol("stillmedia", |ctx, request, responder| {
            let state = ctx
                .app_handle()
                .try_state::<Arc<Backend>>()
                .map(|s| s.inner().clone());
            let parsed = media_path(request.uri().path());
            tauri::async_runtime::spawn_blocking(move || {
                if let (Some(backend), Some(("video", id))) = (state.as_ref(), parsed) {
                    responder.respond(movie::respond(backend, id, &request));
                    return;
                }
                let bytes = state.and_then(|s| {
                    parsed.and_then(|(dir, id)| {
                        fs::read(s.data.join(dir).join(format!("{id}.jpg"))).ok()
                    })
                });
                let status = if bytes.is_some() { 200 } else { 404 };
                let reply = tauri::http::Response::builder()
                    .status(status)
                    .header("Content-Type", "image/jpeg")
                    .header("Cache-Control", "no-cache")
                    .header("Access-Control-Allow-Origin", "*")
                    .body(bytes.unwrap_or_default())
                    .unwrap();
                responder.respond(reply);
            });
        })
        .invoke_handler(tauri::generate_handler![
            api,
            pick_folder,
            reveal_photo,
            window_material
        ]);
    builder
        .run(context)
        .expect("Stillroom could not initialise its desktop window");
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn restrict_media() {
        assert_eq!(media_path("/thumb%2F17"), Some(("thumbs", 17)));
        assert_eq!(media_path("/preview/1"), Some(("previews", 1)));
        for bad in [
            "/thumb/../x",
            "/face/0",
            "/raw/2",
            "/thumb/1/stuff",
            "/face/8.exe",
        ] {
            assert_eq!(media_path(bad), None);
        }
    }
}
