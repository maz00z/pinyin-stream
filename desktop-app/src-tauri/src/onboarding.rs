use std::env;
use std::ffi::OsStr;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::Duration;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use thiserror::Error;
use tokio::process::{Child, Command as TokioCommand};

pub const SIDECAR_BASE_URL: &str = "http://127.0.0.1:8766";
pub const ANKI_CONNECT_URL: &str = "http://127.0.0.1:8765";
pub const GITHUB_RELEASES_URL: &str = "https://github.com/maz00z/pinyin-stream/releases";
pub const NATIVE_HOST_NAME: &str = "pinyin_stream_host";
pub const NATIVE_HOST_DESCRIPTION: &str = "Pinyin Stream Local Mandarin ASR Sidecar Launcher";
pub const UVX_SIDECAR_SOURCE: &str =
    "git+https://github.com/maz00z/pinyin-stream@v3.2.0#subdirectory=asr-sidecar";
pub const ALLOWED_EXTENSIONS: [&str; 2] =
    ["pinyin-stream@local.dev", "kisskh-companion@local.dev"];

const ALLOWED_EXACT_SETTINGS_URIS: [&str; 2] = [
    "ms-settings:sound",
    "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone",
];

const ALLOWED_URL_PREFIXES: [&str; 5] = [
    "https://github.com/maz00z/pinyin-stream",
    "https://addons.mozilla.org/",
    "https://chromewebstore.google.com/",
    "http://127.0.0.1:8766",
    "http://localhost:8766",
];

#[derive(Debug, Error)]
pub enum OnboardingError {
    #[error("launcher path must not be empty")]
    EmptyLauncherPath,
    #[error("unsafe Windows batch metacharacter in path or argument: {0}")]
    UnsafeBatchPath(String),
    #[error("unsupported or disallowed external target: {0}")]
    UnsupportedUrl(String),
    #[error("could not resolve user home or app-data directory")]
    MissingUserDirectory,
    #[error("filesystem error: {0}")]
    Io(#[from] std::io::Error),
    #[error("serialization error: {0}")]
    Json(#[from] serde_json::Error),
    #[error("command failed ({program}): {detail}")]
    CommandFailed { program: String, detail: String },
    #[error("internal state lock poisoned")]
    StateLockPoisoned,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "lowercase")]
pub enum OsPlatform {
    Windows,
    MacOs,
    Linux,
    #[default]
    Other,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum BrowserKind {
    Firefox,
    Chrome,
    Brave,
    Edge,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DetectedBrowser {
    pub id: String,
    pub name: String,
    pub kind: BrowserKind,
    pub executable_path: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct NativeHostManifest {
    pub name: String,
    pub description: String,
    pub path: String,
    #[serde(rename = "type")]
    pub manifest_type: String,
    pub allowed_extensions: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RegistrationTarget {
    pub browser: String,
    pub manifest_path: String,
    pub registry_key: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RegistrationReport {
    pub launcher_path: String,
    pub targets: Vec<RegistrationTarget>,
    pub registered_count: usize,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SetupStatus {
    pub sidecar_running: bool,
    pub sidecar_version: Option<String>,
    pub models_ready: bool,
    pub dict_ready: bool,
    pub extension_clients: u32,
    pub anki_connected: bool,
    pub nvidia_gpu_detected: bool,
    pub installed_browsers: Vec<DetectedBrowser>,
    pub native_host_registered: bool,
    pub os_platform: OsPlatform,
    pub sidecar_model: Option<String>,
    pub sidecar_detail: Option<String>,
    pub sidecar_owned: bool,
}

impl Default for SetupStatus {
    fn default() -> Self {
        Self {
            sidecar_running: false,
            sidecar_version: None,
            models_ready: false,
            dict_ready: false,
            extension_clients: 0,
            anki_connected: false,
            nvidia_gpu_detected: false,
            installed_browsers: Vec::new(),
            native_host_registered: false,
            os_platform: current_os_platform(),
            sidecar_model: None,
            sidecar_detail: None,
            sidecar_owned: false,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SidecarStartOutcome {
    AlreadyRunningExternal,
    AlreadyRunningOwned,
    StartedLocal,
    StartedUvx,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SidecarStopOutcome {
    StoppedOwned,
    ExternalUntouched,
    NotRunning,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SidecarLaunchSpec {
    pub program: PathBuf,
    pub args: Vec<String>,
    pub working_dir: Option<PathBuf>,
    pub is_local: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct SidecarProbeSummary {
    pub running: bool,
    pub version: Option<String>,
    pub models_ready: bool,
    pub dict_ready: bool,
    pub extension_clients: u32,
    pub model_name: Option<String>,
    pub detail: Option<String>,
}

pub fn current_os_platform() -> OsPlatform {
    if cfg!(target_os = "windows") {
        OsPlatform::Windows
    } else if cfg!(target_os = "macos") {
        OsPlatform::MacOs
    } else if cfg!(target_os = "linux") {
        OsPlatform::Linux
    } else {
        OsPlatform::Other
    }
}

pub fn os_audio_settings_uri_for(platform: OsPlatform) -> &'static str {
    match platform {
        OsPlatform::MacOs => {
            "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"
        }
        OsPlatform::Windows => "ms-settings:sound",
        OsPlatform::Linux | OsPlatform::Other => "",
    }
}

pub fn os_audio_settings_uri() -> &'static str {
    os_audio_settings_uri_for(current_os_platform())
}

pub fn build_native_host_manifest(
    launcher_path: &Path,
) -> Result<NativeHostManifest, OnboardingError> {
    let raw = launcher_path.to_string_lossy().trim().to_string();
    if raw.is_empty() {
        return Err(OnboardingError::EmptyLauncherPath);
    }
    Ok(NativeHostManifest {
        name: NATIVE_HOST_NAME.to_string(),
        description: NATIVE_HOST_DESCRIPTION.to_string(),
        path: raw,
        manifest_type: "stdio".to_string(),
        allowed_extensions: ALLOWED_EXTENSIONS.iter().map(|s| (*s).to_string()).collect(),
    })
}

pub fn native_host_manifest_json(launcher_path: &Path) -> Result<String, OnboardingError> {
    let manifest = build_native_host_manifest(launcher_path)?;
    Ok(serde_json::to_string_pretty(&manifest)?)
}

#[derive(Debug, Clone)]
pub struct BrowserPathEnv {
    pub program_files: Option<PathBuf>,
    pub program_files_x86: Option<PathBuf>,
    pub local_app_data: Option<PathBuf>,
    pub home: Option<PathBuf>,
}

impl BrowserPathEnv {
    pub fn from_system() -> Self {
        Self {
            program_files: env::var_os("ProgramFiles").map(PathBuf::from),
            program_files_x86: env::var_os("ProgramFiles(x86)").map(PathBuf::from),
            local_app_data: env::var_os("LOCALAPPDATA").map(PathBuf::from),
            home: env::var_os("HOME")
                .or_else(|| env::var_os("USERPROFILE"))
                .map(PathBuf::from),
        }
    }
}

fn candidate_browser_paths(
    platform: OsPlatform,
    env_paths: &BrowserPathEnv,
) -> Vec<(BrowserKind, &'static str, &'static str, Vec<PathBuf>)> {
    match platform {
        OsPlatform::Windows => {
            let roots: Vec<PathBuf> = [
                env_paths.program_files.clone(),
                env_paths.program_files_x86.clone(),
                env_paths.local_app_data.clone(),
            ]
            .into_iter()
            .flatten()
            .collect();

            let expand = |suffixes: &[&str]| -> Vec<PathBuf> {
                let mut out = Vec::new();
                for root in &roots {
                    for suffix in suffixes {
                        out.push(root.join(suffix));
                    }
                }
                out
            };

            vec![
                (
                    BrowserKind::Firefox,
                    "firefox",
                    "Mozilla Firefox",
                    expand(&[
                        r"Mozilla Firefox\firefox.exe",
                        r"Firefox Developer Edition\firefox.exe",
                    ]),
                ),
                (
                    BrowserKind::Chrome,
                    "chrome",
                    "Google Chrome",
                    expand(&[r"Google\Chrome\Application\chrome.exe"]),
                ),
                (
                    BrowserKind::Brave,
                    "brave",
                    "Brave Browser",
                    expand(&[r"BraveSoftware\Brave-Browser\Application\brave.exe"]),
                ),
                (
                    BrowserKind::Edge,
                    "edge",
                    "Microsoft Edge",
                    expand(&[r"Microsoft\Edge\Application\msedge.exe"]),
                ),
            ]
        }
        OsPlatform::MacOs => {
            let mut app_dirs = vec![PathBuf::from("/Applications")];
            if let Some(home) = &env_paths.home {
                app_dirs.push(home.join("Applications"));
            }
            let expand = |bundles: &[&str]| -> Vec<PathBuf> {
                let mut out = Vec::new();
                for dir in &app_dirs {
                    for bundle in bundles {
                        out.push(dir.join(bundle));
                    }
                }
                out
            };
            vec![
                (
                    BrowserKind::Firefox,
                    "firefox",
                    "Mozilla Firefox",
                    expand(&["Firefox.app", "Firefox Developer Edition.app"]),
                ),
                (
                    BrowserKind::Chrome,
                    "chrome",
                    "Google Chrome",
                    expand(&["Google Chrome.app"]),
                ),
                (
                    BrowserKind::Brave,
                    "brave",
                    "Brave Browser",
                    expand(&["Brave Browser.app"]),
                ),
                (
                    BrowserKind::Edge,
                    "edge",
                    "Microsoft Edge",
                    expand(&["Microsoft Edge.app"]),
                ),
            ]
        }
        OsPlatform::Linux => vec![
            (
                BrowserKind::Firefox,
                "firefox",
                "Mozilla Firefox",
                vec![
                    PathBuf::from("/usr/bin/firefox"),
                    PathBuf::from("/usr/local/bin/firefox"),
                    PathBuf::from("/snap/bin/firefox"),
                ],
            ),
            (
                BrowserKind::Chrome,
                "chrome",
                "Google Chrome",
                vec![
                    PathBuf::from("/usr/bin/google-chrome"),
                    PathBuf::from("/usr/bin/google-chrome-stable"),
                    PathBuf::from("/usr/bin/chromium"),
                    PathBuf::from("/usr/bin/chromium-browser"),
                ],
            ),
            (
                BrowserKind::Brave,
                "brave",
                "Brave Browser",
                vec![
                    PathBuf::from("/usr/bin/brave-browser"),
                    PathBuf::from("/usr/bin/brave"),
                    PathBuf::from("/snap/bin/brave"),
                ],
            ),
            (
                BrowserKind::Edge,
                "edge",
                "Microsoft Edge",
                vec![
                    PathBuf::from("/usr/bin/microsoft-edge"),
                    PathBuf::from("/usr/bin/microsoft-edge-stable"),
                ],
            ),
        ],
        OsPlatform::Other => Vec::new(),
    }
}

pub fn detect_browsers_with_probe<F>(
    platform: OsPlatform,
    env_paths: &BrowserPathEnv,
    exists: F,
) -> Vec<DetectedBrowser>
where
    F: Fn(&Path) -> bool,
{
    let mut detected = Vec::new();
    for (kind, id, name, candidates) in candidate_browser_paths(platform, env_paths) {
        if let Some(found) = candidates.into_iter().find(|path| exists(path)) {
            detected.push(DetectedBrowser {
                id: id.to_string(),
                name: name.to_string(),
                kind,
                executable_path: found.to_string_lossy().to_string(),
            });
        }
    }
    detected
}

pub fn detect_browsers() -> Vec<DetectedBrowser> {
    let env_paths = BrowserPathEnv::from_system();
    detect_browsers_with_probe(current_os_platform(), &env_paths, |path| path.exists())
}

pub fn native_host_manifest_path_for(
    platform: OsPlatform,
    env_paths: &BrowserPathEnv,
) -> Result<PathBuf, OnboardingError> {
    match platform {
        OsPlatform::MacOs => {
            let home = env_paths
                .home
                .as_ref()
                .ok_or(OnboardingError::MissingUserDirectory)?;
            Ok(home
                .join("Library")
                .join("Application Support")
                .join("Mozilla")
                .join("NativeMessagingHosts")
                .join(format!("{NATIVE_HOST_NAME}.json")))
        }
        OsPlatform::Linux => {
            let home = env_paths
                .home
                .as_ref()
                .ok_or(OnboardingError::MissingUserDirectory)?;
            Ok(home
                .join(".mozilla")
                .join("native-messaging-hosts")
                .join(format!("{NATIVE_HOST_NAME}.json")))
        }
        OsPlatform::Windows => {
            let base = env_paths
                .local_app_data
                .as_ref()
                .or(env_paths.home.as_ref())
                .ok_or(OnboardingError::MissingUserDirectory)?;
            Ok(base
                .join("PinyinStream")
                .join(format!("{NATIVE_HOST_NAME}.json")))
        }
        OsPlatform::Other => Err(OnboardingError::MissingUserDirectory),
    }
}

pub fn find_local_sidecar_dir() -> Option<PathBuf> {
    let mut search_roots = Vec::new();
    if let Ok(cwd) = env::current_dir() {
        search_roots.push(cwd);
    }
    if let Ok(exe) = env::current_exe() {
        if let Some(parent) = exe.parent() {
            search_roots.push(parent.to_path_buf());
        }
    }

    for root in search_roots {
        for ancestor in root.ancestors().take(5) {
            let candidate = ancestor.join("asr-sidecar");
            if candidate.join("pyproject.toml").is_file() {
                return Some(candidate);
            }
        }
    }
    None
}

pub fn sidecar_launch_command(local_sidecar_dir: Option<&Path>) -> SidecarLaunchSpec {
    if let Some(dir) = local_sidecar_dir {
        let venv_python = if cfg!(target_os = "windows") {
            dir.join(".venv").join("Scripts").join("python.exe")
        } else {
            dir.join(".venv").join("bin").join("python")
        };
        if venv_python.is_file() {
            return SidecarLaunchSpec {
                program: venv_python,
                args: vec!["-m".to_string(), "asr_sidecar".to_string()],
                working_dir: Some(dir.to_path_buf()),
                is_local: true,
            };
        }
        return SidecarLaunchSpec {
            program: PathBuf::from("uv"),
            args: vec![
                "run".to_string(),
                "python".to_string(),
                "-m".to_string(),
                "asr_sidecar".to_string(),
            ],
            working_dir: Some(dir.to_path_buf()),
            is_local: true,
        };
    }

    SidecarLaunchSpec {
        program: PathBuf::from("uvx"),
        args: vec![
            "--from".to_string(),
            UVX_SIDECAR_SOURCE.to_string(),
            "pinyin-stream".to_string(),
        ],
        working_dir: None,
        is_local: false,
    }
}

pub fn validate_windows_batch_safe_str(value: &str) -> Result<&str, OnboardingError> {
    if value.trim().is_empty()
        || value.chars().any(|c| {
            matches!(c, '"' | '%' | '!' | '&' | '|' | '<' | '>' | '\r' | '\n') || c.is_control()
        })
    {
        return Err(OnboardingError::UnsafeBatchPath(value.to_string()));
    }
    Ok(value)
}

pub fn render_windows_launcher_bat(
    launcher_path: &Path,
    uvx_source: &str,
) -> Result<String, OnboardingError> {
    let launcher_raw = launcher_path.to_string_lossy();
    validate_windows_batch_safe_str(&launcher_raw)?;
    let safe_source = validate_windows_batch_safe_str(uvx_source)?;
    Ok(format!(
        "@echo off\r\nchcp 65001 >nul\r\nuvx --from \"{safe_source}\" python -m asr_sidecar.native_host %*\r\n"
    ))
}

pub fn resolve_windows_explorer_from(system_root: Option<&OsStr>) -> PathBuf {
    match system_root.filter(|root| !root.is_empty()) {
        Some(root) => PathBuf::from(root).join("explorer.exe"),
        None => PathBuf::from("explorer.exe"),
    }
}

pub fn resolve_windows_reg_from(system_root: Option<&OsStr>) -> PathBuf {
    let root = system_root
        .filter(|root| !root.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(r"C:\Windows"));
    root.join("System32").join("reg.exe")
}

pub fn ensure_default_launcher() -> Result<PathBuf, OnboardingError> {
    if let Some(local_dir) = find_local_sidecar_dir() {
        let local_launcher = if cfg!(target_os = "windows") {
            local_dir.join("native-host-launcher.bat")
        } else {
            local_dir.join("native-host-launcher.sh")
        };
        if local_launcher.is_file() {
            return Ok(local_launcher);
        }
    }

    let env_paths = BrowserPathEnv::from_system();
    let dir = match current_os_platform() {
        OsPlatform::Windows => env_paths
            .local_app_data
            .or(env_paths.home)
            .ok_or(OnboardingError::MissingUserDirectory)?
            .join("PinyinStream"),
        OsPlatform::MacOs | OsPlatform::Linux | OsPlatform::Other => env_paths
            .home
            .ok_or(OnboardingError::MissingUserDirectory)?
            .join(".local")
            .join("share")
            .join("pinyin-stream"),
    };
    fs::create_dir_all(&dir)?;

    if cfg!(target_os = "windows") {
        let launcher = dir.join("native-host-launcher.bat");
        let content = render_windows_launcher_bat(&launcher, UVX_SIDECAR_SOURCE)?;
        fs::write(&launcher, content)?;
        Ok(launcher)
    } else {
        let launcher = dir.join("native-host-launcher.sh");
        let content = format!(
            "#!/usr/bin/env bash\nset -euo pipefail\nexport PATH=\"$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH\"\nexec uvx --from \"{UVX_SIDECAR_SOURCE}\" python -m asr_sidecar.native_host \"$@\"\n"
        );
        fs::write(&launcher, content)?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mut perms = fs::metadata(&launcher)?.permissions();
            perms.set_mode(0o755);
            fs::set_permissions(&launcher, perms)?;
        }
        Ok(launcher)
    }
}

pub fn register_native_messaging_host(
    launcher_path: &Path,
) -> Result<RegistrationReport, OnboardingError> {
    let manifest_json = native_host_manifest_json(launcher_path)?;
    let platform = current_os_platform();
    let env_paths = BrowserPathEnv::from_system();
    let manifest_path = native_host_manifest_path_for(platform, &env_paths)?;

    if let Some(parent) = manifest_path.parent() {
        fs::create_dir_all(parent)?;
    }
    fs::write(&manifest_path, manifest_json.as_bytes())?;

    let manifest_str = manifest_path.to_string_lossy().to_string();
    let mut registry_key = None;

    if platform == OsPlatform::Windows {
        let reg_path = format!(r"HKCU\Software\Mozilla\NativeMessagingHosts\{NATIVE_HOST_NAME}");
        let reg_exe = resolve_windows_reg_from(env::var_os("SystemRoot").as_deref());
        let mut cmd = Command::new(&reg_exe);
        cmd.args([
            "add",
            &reg_path,
            "/ve",
            "/t",
            "REG_SZ",
            "/d",
            &manifest_str,
            "/f",
        ])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
        configure_windows_no_window(&mut cmd);

        let output = cmd.output()?;
        if !output.status.success() {
            return Err(OnboardingError::CommandFailed {
                program: reg_exe.to_string_lossy().to_string(),
                detail: String::from_utf8_lossy(&output.stderr).trim().to_string(),
            });
        }
        registry_key = Some(reg_path);
    }

    let targets = vec![RegistrationTarget {
        browser: "firefox".to_string(),
        manifest_path: manifest_str,
        registry_key,
    }];

    Ok(RegistrationReport {
        launcher_path: launcher_path.to_string_lossy().to_string(),
        registered_count: targets.len(),
        targets,
    })
}

pub fn is_native_host_registered() -> bool {
    let env_paths = BrowserPathEnv::from_system();
    if let Ok(path) = native_host_manifest_path_for(current_os_platform(), &env_paths) {
        if path.is_file() {
            return true;
        }
    }
    if let Some(local_dir) = find_local_sidecar_dir() {
        if local_dir.join(format!("{NATIVE_HOST_NAME}.json")).is_file() {
            return true;
        }
    }
    false
}

pub fn detect_nvidia_gpu() -> bool {
    match current_os_platform() {
        OsPlatform::Windows => {
            let system_root = env::var_os("SystemRoot")
                .map(PathBuf::from)
                .unwrap_or_else(|| PathBuf::from(r"C:\Windows"));
            let system32 = system_root.join("System32");
            system32.join("nvidia-smi.exe").is_file() || system32.join("nvml.dll").is_file()
        }
        OsPlatform::Linux => {
            Path::new("/dev/nvidia0").exists() || Path::new("/usr/bin/nvidia-smi").is_file()
        }
        OsPlatform::MacOs | OsPlatform::Other => false,
    }
}

pub fn parse_sidecar_probes(
    root_json: Option<&Value>,
    state_json: Option<&Value>,
) -> SidecarProbeSummary {
    let root_ok = root_json
        .and_then(|v| v.get("ok"))
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let running = root_ok || state_json.is_some();
    if !running {
        return SidecarProbeSummary::default();
    }

    let version = root_json
        .and_then(|v| v.get("version"))
        .and_then(Value::as_str)
        .or_else(|| {
            state_json
                .and_then(|v| v.get("version"))
                .and_then(Value::as_str)
        })
        .map(ToString::to_string)
        .or_else(|| Some(env!("CARGO_PKG_VERSION").to_string()));

    let dict_ready = state_json
        .and_then(|v| v.get("dict_ready"))
        .and_then(Value::as_bool)
        .or_else(|| {
            root_json
                .and_then(|v| v.get("dict_ready"))
                .and_then(Value::as_bool)
        })
        .unwrap_or(false);

    let status_obj = state_json.and_then(|v| v.get("status"));
    let status_state = status_obj
        .and_then(|s| s.get("state"))
        .and_then(Value::as_str)
        .unwrap_or("");
    let model_name = status_obj
        .and_then(|s| s.get("model_name"))
        .and_then(Value::as_str)
        .map(ToString::to_string);
    let detail = status_obj
        .and_then(|s| s.get("detail"))
        .and_then(Value::as_str)
        .map(ToString::to_string);

    let models_ready = matches!(status_state, "ready" | "listening" | "running")
        || (root_ok && status_state != "error" && status_state != "loading");

    let explicit_clients = state_json
        .and_then(|v| v.get("extension_clients").or_else(|| v.get("ws_clients")))
        .and_then(Value::as_u64)
        .and_then(|n| u32::try_from(n).ok());

    let inferred_active = state_json.is_some_and(|v| {
        let seq_active = v.get("seq").and_then(Value::as_u64).unwrap_or(0) > 0;
        let cues_active = v
            .get("lookahead_cues_count")
            .and_then(Value::as_u64)
            .unwrap_or(0)
            > 0;
        let tab_audio = v
            .get("tab_audio_active")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        let episode_active = v
            .get("lookahead_status")
            .and_then(|ls| ls.get("episode_key"))
            .and_then(Value::as_str)
            .is_some_and(|key| !key.is_empty());
        seq_active || cues_active || tab_audio || episode_active
    });

    let extension_clients = match explicit_clients {
        Some(count) => count,
        None if inferred_active => 1,
        None => 0,
    };

    SidecarProbeSummary {
        running,
        version,
        models_ready,
        dict_ready,
        extension_clients,
        model_name,
        detail,
    }
}

pub async fn probe_sidecar_http(client: &reqwest::Client) -> SidecarProbeSummary {
    let root_url = format!("{SIDECAR_BASE_URL}/");
    let state_url = format!("{SIDECAR_BASE_URL}/state");

    let root_json = match client
        .get(&root_url)
        .timeout(Duration::from_millis(750))
        .send()
        .await
    {
        Ok(resp) if resp.status().is_success() => resp.json::<Value>().await.ok(),
        _ => None,
    };

    let state_json = match client
        .get(&state_url)
        .timeout(Duration::from_millis(750))
        .send()
        .await
    {
        Ok(resp) if resp.status().is_success() => resp.json::<Value>().await.ok(),
        _ => None,
    };

    parse_sidecar_probes(root_json.as_ref(), state_json.as_ref())
}

pub async fn probe_anki_connect(client: &reqwest::Client) -> bool {
    let payload = serde_json::json!({
        "action": "version",
        "version": 6
    });
    match client
        .post(ANKI_CONNECT_URL)
        .timeout(Duration::from_millis(500))
        .json(&payload)
        .send()
        .await
    {
        Ok(resp) if resp.status().is_success() => resp
            .json::<Value>()
            .await
            .ok()
            .is_some_and(|v| v.get("result").is_some() && v.get("error").is_none_or(Value::is_null)),
        _ => false,
    }
}

fn matches_allowed_url_prefix(raw: &str, prefix: &str) -> bool {
    if raw == prefix {
        return true;
    }
    let Some(rest) = raw.strip_prefix(prefix) else {
        return false;
    };
    if prefix.ends_with('/') {
        return true;
    }
    rest.starts_with('/') || rest.starts_with('?') || rest.starts_with('#')
}

pub fn validate_external_target(raw: &str) -> Result<&str, OnboardingError> {
    if raw.is_empty()
        || raw.chars().any(|c| {
            c.is_whitespace()
                || c.is_control()
                || matches!(c, '"' | '\'' | '|' | ';' | '`' | '$' | '<' | '>' | '\\')
        })
    {
        return Err(OnboardingError::UnsupportedUrl(raw.to_string()));
    }

    if ALLOWED_EXACT_SETTINGS_URIS.contains(&raw) {
        return Ok(raw);
    }

    let before_query_or_frag = raw.split(['?', '#']).next().unwrap_or(raw);
    if before_query_or_frag.contains('&') {
        return Err(OnboardingError::UnsupportedUrl(raw.to_string()));
    }

    let path_has_traversal = before_query_or_frag
        .split('/')
        .any(|segment| segment == ".." || segment.to_ascii_lowercase().contains("%2e"));
    if path_has_traversal {
        return Err(OnboardingError::UnsupportedUrl(raw.to_string()));
    }

    if ALLOWED_URL_PREFIXES
        .iter()
        .any(|prefix| matches_allowed_url_prefix(raw, prefix))
    {
        return Ok(raw);
    }

    Err(OnboardingError::UnsupportedUrl(raw.to_string()))
}

pub fn open_url_or_uri(target: &str) -> Result<(), OnboardingError> {
    let safe_target = validate_external_target(target)?;
    let mut cmd = match current_os_platform() {
        OsPlatform::Windows => {
            let explorer = resolve_windows_explorer_from(env::var_os("SystemRoot").as_deref());
            let mut c = Command::new(explorer);
            c.arg(safe_target);
            c
        }
        OsPlatform::MacOs => {
            let mut c = Command::new("open");
            c.arg(safe_target);
            c
        }
        OsPlatform::Linux | OsPlatform::Other => {
            let mut c = Command::new("xdg-open");
            c.arg(safe_target);
            c
        }
    };
    cmd.stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    configure_windows_no_window(&mut cmd);
    cmd.spawn()?;
    Ok(())
}

pub struct SidecarProcessManager {
    owned_child: Mutex<Option<Child>>,
}

impl Default for SidecarProcessManager {
    fn default() -> Self {
        Self::new()
    }
}

impl SidecarProcessManager {
    pub fn new() -> Self {
        Self {
            owned_child: Mutex::new(None),
        }
    }

    pub fn has_owned_child(&self) -> bool {
        let Ok(mut guard) = self.owned_child.lock() else {
            return false;
        };
        if let Some(child) = guard.as_mut() {
            match child.try_wait() {
                Ok(None) => return true,
                Ok(Some(_)) | Err(_) => {
                    *guard = None;
                }
            }
        }
        false
    }

    pub async fn start(
        &self,
        client: &reqwest::Client,
    ) -> Result<SidecarStartOutcome, OnboardingError> {
        if self.has_owned_child() {
            return Ok(SidecarStartOutcome::AlreadyRunningOwned);
        }

        let probe = probe_sidecar_http(client).await;
        if probe.running {
            return Ok(SidecarStartOutcome::AlreadyRunningExternal);
        }

        let local_dir = find_local_sidecar_dir();
        let spec = sidecar_launch_command(local_dir.as_deref());

        let mut cmd = TokioCommand::new(&spec.program);
        cmd.args(&spec.args)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        if let Some(dir) = &spec.working_dir {
            cmd.current_dir(dir);
        }
        configure_tokio_windows_no_window(&mut cmd);

        let child = cmd.spawn()?;
        let mut guard = self
            .owned_child
            .lock()
            .map_err(|_| OnboardingError::StateLockPoisoned)?;
        *guard = Some(child);

        if spec.is_local {
            Ok(SidecarStartOutcome::StartedLocal)
        } else {
            Ok(SidecarStartOutcome::StartedUvx)
        }
    }

    pub fn stop_owned(&self) -> Result<SidecarStopOutcome, OnboardingError> {
        let mut guard = self
            .owned_child
            .lock()
            .map_err(|_| OnboardingError::StateLockPoisoned)?;
        let Some(mut child) = guard.take() else {
            return Ok(SidecarStopOutcome::NotRunning);
        };
        if let Ok(Some(_)) = child.try_wait() {
            return Ok(SidecarStopOutcome::NotRunning);
        }
        let _ = child.start_kill();
        Ok(SidecarStopOutcome::StoppedOwned)
    }

    pub async fn stop_if_owned(
        &self,
        client: &reqwest::Client,
    ) -> Result<SidecarStopOutcome, OnboardingError> {
        let outcome = self.stop_owned()?;
        if outcome == SidecarStopOutcome::StoppedOwned {
            return Ok(outcome);
        }
        if probe_sidecar_http(client).await.running {
            return Ok(SidecarStopOutcome::ExternalUntouched);
        }
        Ok(SidecarStopOutcome::NotRunning)
    }

    pub async fn restart(
        &self,
        client: &reqwest::Client,
    ) -> Result<SidecarStartOutcome, OnboardingError> {
        let _ = self.stop_owned();
        tokio::time::sleep(Duration::from_millis(250)).await;
        self.start(client).await
    }
}

pub async fn collect_setup_status(
    client: &reqwest::Client,
    sidecar: &SidecarProcessManager,
) -> SetupStatus {
    let (probe, anki_connected) = tokio::join!(
        probe_sidecar_http(client),
        probe_anki_connect(client),
    );

    SetupStatus {
        sidecar_running: probe.running,
        sidecar_version: probe.version,
        models_ready: probe.models_ready,
        dict_ready: probe.dict_ready,
        extension_clients: probe.extension_clients,
        anki_connected,
        nvidia_gpu_detected: detect_nvidia_gpu(),
        installed_browsers: detect_browsers(),
        native_host_registered: is_native_host_registered(),
        os_platform: current_os_platform(),
        sidecar_model: probe.model_name,
        sidecar_detail: probe.detail,
        sidecar_owned: sidecar.has_owned_child(),
    }
}

#[cfg(target_os = "windows")]
fn configure_windows_no_window(cmd: &mut Command) {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    cmd.creation_flags(CREATE_NO_WINDOW);
}

#[cfg(not(target_os = "windows"))]
fn configure_windows_no_window(_cmd: &mut Command) {}

#[cfg(target_os = "windows")]
fn configure_tokio_windows_no_window(cmd: &mut TokioCommand) {
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    cmd.creation_flags(CREATE_NO_WINDOW);
}

#[cfg(not(target_os = "windows"))]
fn configure_tokio_windows_no_window(_cmd: &mut TokioCommand) {}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn manifest_json_contains_expected_host_fields() {
        let launcher = Path::new("/opt/pinyin-stream/native-host-launcher.sh");
        let raw = native_host_manifest_json(launcher);
        assert!(raw.is_ok());
        if let Ok(json_str) = raw {
            let parsed: Result<Value, _> = serde_json::from_str(&json_str);
            assert!(parsed.is_ok());
            if let Ok(val) = parsed {
                assert_eq!(val["name"], NATIVE_HOST_NAME);
                assert_eq!(val["type"], "stdio");
                assert_eq!(val["path"], "/opt/pinyin-stream/native-host-launcher.sh");
                assert_eq!(val["allowed_extensions"][0], "pinyin-stream@local.dev");
                assert_eq!(val["allowed_extensions"][1], "kisskh-companion@local.dev");
            }
        }
    }

    #[test]
    fn manifest_rejects_empty_launcher_path() {
        let result = build_native_host_manifest(Path::new("   "));
        assert!(matches!(result, Err(OnboardingError::EmptyLauncherPath)));
    }

    #[test]
    fn audio_settings_uri_matches_each_platform() {
        assert_eq!(
            os_audio_settings_uri_for(OsPlatform::MacOs),
            "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"
        );
        assert_eq!(
            os_audio_settings_uri_for(OsPlatform::Windows),
            "ms-settings:sound"
        );
        assert_eq!(os_audio_settings_uri_for(OsPlatform::Linux), "");
        assert_eq!(os_audio_settings_uri_for(OsPlatform::Other), "");
    }

    #[test]
    fn detect_browsers_serializes_cleanly_across_platforms() {
        let env_paths = BrowserPathEnv {
            program_files: Some(PathBuf::from(r"C:\Program Files")),
            program_files_x86: Some(PathBuf::from(r"C:\Program Files (x86)")),
            local_app_data: Some(PathBuf::from(r"C:\Users\dev\AppData\Local")),
            home: Some(PathBuf::from("/Users/dev")),
        };

        let mac_browsers = detect_browsers_with_probe(OsPlatform::MacOs, &env_paths, |path| {
            let s = path.to_string_lossy();
            s.ends_with("Firefox.app") || s.ends_with("Brave Browser.app")
        });
        assert_eq!(mac_browsers.len(), 2);
        assert_eq!(mac_browsers[0].kind, BrowserKind::Firefox);
        assert_eq!(mac_browsers[1].kind, BrowserKind::Brave);

        let serialized = serde_json::to_string(&mac_browsers);
        assert!(serialized.is_ok());
        if let Ok(json_str) = serialized {
            assert!(json_str.contains("\"firefox\""));
            assert!(json_str.contains("\"brave\""));
        }

        let linux_browsers = detect_browsers_with_probe(OsPlatform::Linux, &env_paths, |path| {
            path == Path::new("/usr/bin/google-chrome")
        });
        assert_eq!(linux_browsers.len(), 1);
        assert_eq!(linux_browsers[0].kind, BrowserKind::Chrome);
    }

    #[test]
    fn setup_status_defaults_never_panic_and_serialize() {
        let status = SetupStatus::default();
        assert!(!status.sidecar_running);
        assert_eq!(status.extension_clients, 0);
        assert!(!status.anki_connected);
        let serialized = serde_json::to_value(&status);
        assert!(serialized.is_ok());
        if let Ok(val) = serialized {
            assert_eq!(val["sidecar_running"], false);
            assert_eq!(val["dict_ready"], false);
            assert_eq!(val["models_ready"], false);
        }
    }

    #[test]
    fn parse_sidecar_probes_handles_live_and_idle_states() {
        let root = serde_json::json!({
            "ok": true,
            "service": "pinyin-stream-sidecar",
            "dict_ready": true
        });
        let state = serde_json::json!({
            "seq": 4,
            "status": {
                "state": "ready",
                "model_name": "SenseVoiceSmall-int8",
                "detail": "VOD Lookahead ready"
            },
            "lookahead_status": {
                "episode_key": "ep-01"
            },
            "lookahead_cues_count": 12,
            "dict_ready": true
        });

        let summary = parse_sidecar_probes(Some(&root), Some(&state));
        assert!(summary.running);
        assert!(summary.models_ready);
        assert!(summary.dict_ready);
        assert_eq!(summary.extension_clients, 1);
        assert_eq!(summary.model_name.as_deref(), Some("SenseVoiceSmall-int8"));

        let offline = parse_sidecar_probes(None, None);
        assert!(!offline.running);
        assert_eq!(offline.extension_clients, 0);
    }

    #[test]
    fn sidecar_launch_command_falls_back_to_pinned_uvx_tag_when_no_local_dir() {
        let spec = sidecar_launch_command(None);
        assert!(!spec.is_local);
        assert_eq!(spec.program, PathBuf::from("uvx"));
        assert_eq!(spec.args[0], "--from");
        assert_eq!(
            spec.args[1],
            "git+https://github.com/maz00z/pinyin-stream@v3.2.0#subdirectory=asr-sidecar"
        );
        assert!(spec.args[1].contains("@v3.2.0#subdirectory=asr-sidecar"));
        assert_eq!(spec.args[2], "pinyin-stream");
    }

    #[test]
    fn validate_external_target_enforces_strict_allowlist_and_blocks_unsafe_inputs() {
        assert_eq!(
            validate_external_target(GITHUB_RELEASES_URL).ok(),
            Some(GITHUB_RELEASES_URL)
        );
        assert!(validate_external_target("https://github.com/maz00z/pinyin-stream").is_ok());
        assert!(
            validate_external_target("https://github.com/maz00z/pinyin-stream?a=1&b=2").is_ok()
        );
        assert!(
            validate_external_target("https://addons.mozilla.org/en-US/firefox/addon/pinyin-stream/")
                .is_ok()
        );
        assert!(
            validate_external_target("https://chromewebstore.google.com/detail/pinyin-stream/abc")
                .is_ok()
        );
        assert!(validate_external_target("http://127.0.0.1:8766/setup").is_ok());
        assert!(validate_external_target("http://localhost:8766/setup?tab=2&auto=1").is_ok());
        assert!(validate_external_target("ms-settings:sound").is_ok());
        assert!(
            validate_external_target(
                "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"
            )
            .is_ok()
        );

        let rejected = [
            "",
            "https://evil.example/phish",
            "https://github.com/maz00z/pinyin-stream-evil",
            "https://github.com/maz00z/pinyin-stream/../other",
            "https://addons.mozilla.org.evil.example/",
            "http://127.0.0.1:87660/setup",
            "http://localhost:8766.evil.example/setup",
            "file:///C:/Windows/win.ini",
            "file:///etc/passwd",
            "javascript:alert(1)",
            "ms-settings:privacy-microphone",
            "https://github.com/maz00z/pinyin-stream/releases extra",
            " https://github.com/maz00z/pinyin-stream/releases",
            "https://github.com/maz00z/pinyin-stream/releases\"quote",
            "https://github.com/maz00z/pinyin-stream/releases'quote",
            "https://github.com/maz00z/pinyin-stream/releases\r\ncalc.exe",
            "https://github.com/maz00z/pinyin-stream/releases\x07",
            "https://github.com/maz00z/pinyin-stream/releases|calc",
            "https://github.com/maz00z/pinyin-stream/releases;calc",
            "https://github.com/maz00z/pinyin-stream/releases`id`",
            "https://github.com/maz00z/pinyin-stream/releases$HOME",
            "https://github.com/maz00z/pinyin-stream/releases<x>",
            "https://github.com/maz00z/pinyin-stream/releases&calc",
        ];

        for bad in rejected {
            assert!(
                validate_external_target(bad).is_err(),
                "expected target to be rejected: {bad:?}"
            );
        }
    }

    #[test]
    fn windows_batch_validation_rejects_metacharacters_and_emits_utf8_launcher() {
        let safe_path = Path::new(r"C:\Users\dev\AppData\Local\PinyinStream\native-host-launcher.bat");
        let rendered = render_windows_launcher_bat(safe_path, UVX_SIDECAR_SOURCE);
        assert!(rendered.is_ok());
        if let Ok(script) = rendered {
            assert!(script.starts_with("@echo off\r\nchcp 65001 >nul\r\n"));
            assert!(script.contains("@v3.2.0#subdirectory=asr-sidecar"));
        }

        let unsafe_values = [
            "",
            "   ",
            r#"C:\Users\bad"quote\launcher.bat"#,
            r"C:\Users\%TEMP%\launcher.bat",
            r"C:\Users\bang!dir\launcher.bat",
            r"C:\Users\a&calc\launcher.bat",
            r"C:\Users\a|calc\launcher.bat",
            r"C:\Users\a<b\launcher.bat",
            r"C:\Users\a>b\launcher.bat",
            "C:\\Users\\line\rbreak\\launcher.bat",
            "C:\\Users\\line\nbreak\\launcher.bat",
        ];

        for bad in unsafe_values {
            assert!(
                matches!(
                    validate_windows_batch_safe_str(bad),
                    Err(OnboardingError::UnsafeBatchPath(_))
                ),
                "expected batch validator to reject: {bad:?}"
            );
            assert!(render_windows_launcher_bat(Path::new(bad), UVX_SIDECAR_SOURCE).is_err());
        }
    }

    #[test]
    fn windows_system_binary_resolvers_use_system_root_with_safe_fallbacks() {
        assert_eq!(
            resolve_windows_explorer_from(Some(OsStr::new(r"D:\Windows"))),
            PathBuf::from(r"D:\Windows\explorer.exe")
        );
        assert_eq!(
            resolve_windows_explorer_from(None),
            PathBuf::from("explorer.exe")
        );
        assert_eq!(
            resolve_windows_reg_from(Some(OsStr::new(r"D:\Windows"))),
            PathBuf::from(r"D:\Windows\System32\reg.exe")
        );
        assert_eq!(
            resolve_windows_reg_from(None),
            PathBuf::from(r"C:\Windows\System32\reg.exe")
        );
    }
}
