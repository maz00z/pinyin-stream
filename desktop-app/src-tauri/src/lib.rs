pub mod onboarding;

use std::time::Duration;

use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, RunEvent, State, WindowEvent};

use crate::onboarding::{
    collect_setup_status, get_pairing_token_info, open_url_or_uri, os_audio_settings_uri,
    PairingTokenInfo, SetupStatus, SidecarProcessManager, SidecarStartOutcome, SidecarStopOutcome,
    GITHUB_RELEASES_URL,
};

pub struct AppState {
    pub sidecar: SidecarProcessManager,
    pub http: reqwest::Client,
}

impl AppState {
    fn try_new() -> Result<Self, String> {
        let http = reqwest::Client::builder()
            .timeout(Duration::from_secs(2))
            .build()
            .map_err(|err| format!("failed to initialize HTTP client: {err}"))?;
        Ok(Self {
            sidecar: SidecarProcessManager::new(),
            http,
        })
    }
}

#[tauri::command]
async fn get_setup_status(state: State<'_, AppState>) -> Result<SetupStatus, String> {
    Ok(collect_setup_status(&state.http, &state.sidecar).await)
}

#[tauri::command]
fn get_pairing_token() -> Result<PairingTokenInfo, String> {
    get_pairing_token_info().map_err(|err| err.to_string())
}

#[tauri::command]
async fn start_sidecar(state: State<'_, AppState>) -> Result<SidecarStartOutcome, String> {
    state
        .sidecar
        .start(&state.http)
        .await
        .map_err(|err| err.to_string())
}

#[tauri::command]
async fn stop_sidecar(state: State<'_, AppState>) -> Result<SidecarStopOutcome, String> {
    state
        .sidecar
        .stop_if_owned(&state.http)
        .await
        .map_err(|err| err.to_string())
}

#[tauri::command]
async fn restart_sidecar(state: State<'_, AppState>) -> Result<SidecarStartOutcome, String> {
    state
        .sidecar
        .restart(&state.http)
        .await
        .map_err(|err| err.to_string())
}

#[tauri::command]
fn open_external_url(url: String) -> Result<(), String> {
    open_url_or_uri(&url).map_err(|err| err.to_string())
}

#[tauri::command]
fn open_audio_permissions() -> Result<String, String> {
    let uri = os_audio_settings_uri();
    if uri.is_empty() {
        return Ok("linux_no_permission_dialog".to_string());
    }
    open_url_or_uri(uri).map_err(|err| err.to_string())?;
    Ok(uri.to_string())
}

#[tauri::command]
fn hide_to_tray(app: AppHandle) -> Result<(), String> {
    if let Some(window) = app.get_webview_window("main") {
        window.hide().map_err(|err| err.to_string())?;
    }
    Ok(())
}

fn show_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn build_tray(app: &AppHandle) -> tauri::Result<()> {
    let open_wizard =
        MenuItem::with_id(app, "open_wizard", "Open Setup Wizard", true, None::<&str>)?;
    let restart_sidecar_item = MenuItem::with_id(
        app,
        "restart_sidecar",
        "Start / Restart Sidecar",
        true,
        None::<&str>,
    )?;
    let open_releases = MenuItem::with_id(
        app,
        "open_releases",
        "Open GitHub Releases",
        true,
        None::<&str>,
    )?;
    let separator = PredefinedMenuItem::separator(app)?;
    let quit = MenuItem::with_id(app, "quit", "Quit PinyinStream", true, None::<&str>)?;

    let menu = Menu::with_items(
        app,
        &[
            &open_wizard,
            &restart_sidecar_item,
            &open_releases,
            &separator,
            &quit,
        ],
    )?;

    let mut builder = TrayIconBuilder::with_id("pinyin-stream-tray")
        .menu(&menu)
        .tooltip("PinyinStream Companion")
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id().as_ref() {
            "open_wizard" => show_main_window(app),
            "restart_sidecar" => {
                let handle = app.clone();
                tauri::async_runtime::spawn(async move {
                    let state = handle.state::<AppState>();
                    if let Err(err) = state.sidecar.restart(&state.http).await {
                        eprintln!("PinyinStream sidecar restart error: {err}");
                    }
                });
            }
            "open_releases" => {
                let _ = open_url_or_uri(GITHUB_RELEASES_URL);
            }
            "quit" => {
                let state = app.state::<AppState>();
                if let Err(err) = state.sidecar.stop_owned_sync() {
                    eprintln!("PinyinStream sidecar stop error: {err}");
                }
                app.exit(0);
            }
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                show_main_window(tray.app_handle());
            }
        });

    if let Some(icon) = app.default_window_icon().cloned() {
        builder = builder.icon(icon);
    }

    let _tray = builder.build(app)?;
    Ok(())
}

pub fn run() {
    let app_state = match AppState::try_new() {
        Ok(state) => state,
        Err(err) => {
            eprintln!("PinyinStream initialization error: {err}");
            return;
        }
    };

    let build_result = tauri::Builder::default()
        .manage(app_state)
        .invoke_handler(tauri::generate_handler![
            get_setup_status,
            get_pairing_token,
            start_sidecar,
            stop_sidecar,
            restart_sidecar,
            open_external_url,
            open_audio_permissions,
            hide_to_tray
        ])
        .setup(|app| {
            if let Ok(resource_dir) = app.path().resource_dir() {
                let state = app.state::<AppState>();
                state.sidecar.set_resource_dir(resource_dir);
            }
            build_tray(app.handle())?;
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .build(tauri::generate_context!());

    match build_result {
        Ok(app) => {
            app.run(|handle, event| {
                if let RunEvent::Exit = event {
                    let state = handle.state::<AppState>();
                    if let Err(err) = state.sidecar.stop_owned_sync() {
                        eprintln!("PinyinStream sidecar stop error: {err}");
                    }
                }
            });
        }
        Err(err) => {
            eprintln!("PinyinStream Tauri runtime error: {err}");
        }
    }
}
