use std::collections::VecDeque;
use std::env;
use std::ffi::{OsStr, OsString};
use std::fs;
use std::future::poll_fn;
use std::path::{Path, PathBuf};
use std::pin::Pin;
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use thiserror::Error;
use tokio::io::{AsyncRead, ReadBuf};
use tokio::process::{Child, Command as TokioCommand};

pub const SIDECAR_BASE_URL: &str = "http://127.0.0.1:8766";
pub const SIDECAR_SERVICE_NAME: &str = "pinyin-stream-sidecar";
pub const ANKI_CONNECT_URL: &str = "http://127.0.0.1:8765";
pub const GITHUB_RELEASES_URL: &str = "https://github.com/maz00z/pinyin-stream/releases";
pub const DEV_SIDECAR_DIR_ENV: &str = "PINYINSTREAM_DEV_SIDECAR_DIR";
pub const UV_PYTHON_VERSION: &str = "3.12";
pub const UVX_SIDECAR_SOURCE: &str =
    "https://github.com/maz00z/pinyin-stream/archive/refs/tags/v3.3.0.tar.gz#subdirectory=asr-sidecar";
pub const MAX_LOG_TAIL_LINES: usize = 40;

const MAX_LOG_LINE_CHARS: usize = 512;
const SIDECAR_STARTUP_TIMEOUT: Duration = Duration::from_secs(300);
const SIDECAR_POLL_INTERVAL: Duration = Duration::from_millis(200);
const SIDECAR_STOP_TIMEOUT: Duration = Duration::from_secs(5);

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
    #[error("unsupported or disallowed external target: {0}")]
    UnsupportedUrl(String),
    #[error("could not resolve user home or app-data directory")]
    MissingUserDirectory,
    #[error("filesystem error: {0}")]
    Io(#[from] std::io::Error),
    #[error("serialization error: {0}")]
    Json(#[from] serde_json::Error),
    #[error("internal state lock poisoned")]
    StateLockPoisoned,
    #[error("sidecar process exited before becoming healthy ({status})")]
    SidecarExitedEarly { status: String },
    #[error("timed out waiting for sidecar /health readiness")]
    SidecarStartupTimeout,
    #[error("timed out waiting for sidecar process to exit")]
    SidecarStopTimeout,
    #[error("failed to terminate sidecar process: {0}")]
    SidecarKillFailed(String),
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
pub struct SidecarHealthResponse {
    pub ok: bool,
    pub service: String,
    pub version: String,
    pub schema_version: u32,
    pub auth_required: bool,
    pub models_ready: bool,
    pub active_ws_clients: usize,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct PairingTokenInfo {
    pub available: bool,
    pub token: Option<String>,
    pub masked: Option<String>,
    pub token_path: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "snake_case")]
pub enum StartupPhase {
    #[default]
    Idle,
    BootstrappingRuntime,
    DownloadingModels,
    StartingServer,
    Ready,
    Error,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SetupStatus {
    pub sidecar_running: bool,
    pub sidecar_version: Option<String>,
    pub sidecar_schema_version: Option<u32>,
    pub auth_required: bool,
    pub pairing_token_available: bool,
    pub models_ready: bool,
    pub dict_ready: bool,
    pub active_ws_clients: usize,
    pub anki_connected: bool,
    pub nvidia_gpu_detected: bool,
    pub installed_browsers: Vec<DetectedBrowser>,
    pub os_platform: OsPlatform,
    pub sidecar_model: Option<String>,
    pub sidecar_detail: Option<String>,
    pub sidecar_owned: bool,
    pub runtime_bundled: bool,
    pub startup_phase: StartupPhase,
    pub last_error: Option<String>,
    pub last_log_tail: Vec<String>,
}

pub type SidecarStatus = SetupStatus;

impl Default for SetupStatus {
    fn default() -> Self {
        Self {
            sidecar_running: false,
            sidecar_version: None,
            sidecar_schema_version: None,
            auth_required: false,
            pairing_token_available: false,
            models_ready: false,
            dict_ready: false,
            active_ws_clients: 0,
            anki_connected: false,
            nvidia_gpu_detected: false,
            installed_browsers: Vec::new(),
            os_platform: current_os_platform(),
            sidecar_model: None,
            sidecar_detail: None,
            sidecar_owned: false,
            runtime_bundled: false,
            startup_phase: StartupPhase::Idle,
            last_error: None,
            last_log_tail: Vec::new(),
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
pub struct ResolvedBinary {
    pub path: PathBuf,
    pub bundled: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SidecarLaunchSpec {
    pub program: PathBuf,
    pub args: Vec<String>,
    pub working_dir: Option<PathBuf>,
    pub is_local: bool,
    pub runtime_bundled: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LogRingBuffer {
    max_lines: usize,
    lines: VecDeque<String>,
}

impl Default for LogRingBuffer {
    fn default() -> Self {
        Self::new(MAX_LOG_TAIL_LINES)
    }
}

impl LogRingBuffer {
    pub fn new(max_lines: usize) -> Self {
        let cap = max_lines.max(1);
        Self {
            max_lines: cap,
            lines: VecDeque::with_capacity(cap),
        }
    }

    pub fn clear(&mut self) {
        self.lines.clear();
    }

    pub fn push_line(&mut self, raw: &str) {
        let segment = raw
            .rsplit('\r')
            .find(|part| !part.trim().is_empty())
            .unwrap_or(raw);
        let trimmed = segment.trim();
        if trimmed.is_empty() {
            return;
        }
        let clipped: String = trimmed.chars().take(MAX_LOG_LINE_CHARS).collect();
        if self.lines.len() >= self.max_lines {
            self.lines.pop_front();
        }
        self.lines.push_back(clipped);
    }

    pub fn as_vec(&self) -> Vec<String> {
        self.lines.iter().cloned().collect()
    }

    pub fn last_line(&self) -> Option<&str> {
        self.lines.back().map(String::as_str)
    }
}

pub fn classify_startup_phase(line: &str, current: StartupPhase) -> StartupPhase {
    let lower = line.to_ascii_lowercase();
    if lower.contains("server ready")
        || lower.contains("bearer authentication enabled")
        || lower.contains("vod lookahead ready")
        || lower.contains("127.0.0.1:8766")
        || lower.contains("running on http")
    {
        return StartupPhase::StartingServer;
    }

    if lower.contains("sensevoice")
        || lower.contains("silero_vad")
        || lower.contains("silero vad")
        || lower.contains("cedict")
        || lower.contains("loading models")
        || lower.contains("model.int8.onnx")
        || lower.contains("extracting ")
        || lower.contains("downloading https://github.com/k2-fsa")
    {
        return StartupPhase::DownloadingModels;
    }

    if matches!(current, StartupPhase::Idle | StartupPhase::BootstrappingRuntime)
        && (lower.contains("downloading cpython")
            || lower.contains("installed ")
            || lower.contains("resolved ")
            || lower.contains("building ")
            || lower.contains("built ")
            || lower.contains("prepared ")
            || lower.contains("using python")
            || lower.contains("creating virtual environment"))
    {
        return StartupPhase::BootstrappingRuntime;
    }

    current
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct TelemetrySnapshot {
    pub startup_phase: StartupPhase,
    pub last_error: Option<String>,
    pub last_log_tail: Vec<String>,
}

#[derive(Debug, Default)]
struct SidecarTelemetry {
    startup_phase: StartupPhase,
    last_error: Option<String>,
    logs: LogRingBuffer,
}

impl SidecarTelemetry {
    fn begin_start(&mut self, is_local: bool) {
        self.logs.clear();
        self.last_error = None;
        self.startup_phase = if is_local {
            StartupPhase::StartingServer
        } else {
            StartupPhase::BootstrappingRuntime
        };
    }

    fn record_log_line(&mut self, raw: &str) {
        self.logs.push_line(raw);
        if let Some(last) = self.logs.last_line() {
            if self.startup_phase != StartupPhase::Error && self.startup_phase != StartupPhase::Ready
            {
                self.startup_phase = classify_startup_phase(last, self.startup_phase);
            }
        }
    }

    fn mark_health_phase(&mut self, models_ready: bool) {
        self.last_error = None;
        self.startup_phase = if models_ready {
            StartupPhase::Ready
        } else {
            StartupPhase::DownloadingModels
        };
    }

    fn mark_error(&mut self, message: String) {
        self.startup_phase = StartupPhase::Error;
        self.last_error = Some(message);
    }

    fn mark_idle(&mut self) {
        self.startup_phase = StartupPhase::Idle;
        self.last_error = None;
    }

    fn snapshot(&self) -> TelemetrySnapshot {
        TelemetrySnapshot {
            startup_phase: self.startup_phase,
            last_error: self.last_error.clone(),
            last_log_tail: self.logs.as_vec(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct SidecarProbeSummary {
    pub running: bool,
    pub version: Option<String>,
    pub schema_version: Option<u32>,
    pub auth_required: bool,
    pub models_ready: bool,
    pub dict_ready: bool,
    pub active_ws_clients: usize,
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

#[derive(Debug, Clone)]
pub struct BrowserPathEnv {
    pub program_files: Option<PathBuf>,
    pub program_files_x86: Option<PathBuf>,
    pub local_app_data: Option<PathBuf>,
    pub xdg_data_home: Option<PathBuf>,
    pub home: Option<PathBuf>,
}

impl BrowserPathEnv {
    pub fn from_system() -> Self {
        Self {
            program_files: env::var_os("ProgramFiles").map(PathBuf::from),
            program_files_x86: env::var_os("ProgramFiles(x86)").map(PathBuf::from),
            local_app_data: env::var_os("LOCALAPPDATA").map(PathBuf::from),
            xdg_data_home: env::var_os("XDG_DATA_HOME").map(PathBuf::from),
            home: env::var_os("HOME")
                .or_else(|| env::var_os("USERPROFILE"))
                .map(PathBuf::from),
        }
    }
}

pub fn app_data_dir_for(
    platform: OsPlatform,
    env_paths: &BrowserPathEnv,
) -> Result<PathBuf, OnboardingError> {
    match platform {
        OsPlatform::Windows => {
            let base = env_paths
                .local_app_data
                .as_ref()
                .filter(|p| !p.as_os_str().is_empty())
                .ok_or(OnboardingError::MissingUserDirectory)?;
            Ok(base.join("PinyinStream"))
        }
        OsPlatform::MacOs => {
            let home = env_paths
                .home
                .as_ref()
                .filter(|p| !p.as_os_str().is_empty())
                .ok_or(OnboardingError::MissingUserDirectory)?;
            Ok(home
                .join("Library")
                .join("Application Support")
                .join("PinyinStream"))
        }
        OsPlatform::Linux => {
            if let Some(xdg) = env_paths
                .xdg_data_home
                .as_ref()
                .filter(|p| !p.as_os_str().is_empty())
            {
                Ok(xdg.join("pinyinstream"))
            } else {
                let home = env_paths
                    .home
                    .as_ref()
                    .filter(|p| !p.as_os_str().is_empty())
                    .ok_or(OnboardingError::MissingUserDirectory)?;
                Ok(home.join(".local").join("share").join("pinyinstream"))
            }
        }
        OsPlatform::Other => Err(OnboardingError::MissingUserDirectory),
    }
}

pub fn pairing_token_path_for(
    platform: OsPlatform,
    env_paths: &BrowserPathEnv,
) -> Result<PathBuf, OnboardingError> {
    Ok(app_data_dir_for(platform, env_paths)?.join("auth.token"))
}

pub fn read_pairing_token_from(path: &Path) -> Result<Option<String>, OnboardingError> {
    match fs::read_to_string(path) {
        Ok(raw) => {
            let trimmed = raw.trim();
            if trimmed.is_empty()
                || trimmed.chars().any(|c| c.is_control() || c.is_whitespace())
            {
                Ok(None)
            } else {
                Ok(Some(trimmed.to_string()))
            }
        }
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(None),
        Err(err) => Err(OnboardingError::Io(err)),
    }
}

pub fn read_pairing_token() -> Result<Option<String>, OnboardingError> {
    let env_paths = BrowserPathEnv::from_system();
    let path = pairing_token_path_for(current_os_platform(), &env_paths)?;
    read_pairing_token_from(&path)
}

pub fn mask_pairing_token(token: &str) -> String {
    let chars: Vec<char> = token.chars().collect();
    if chars.len() < 10 {
        return "••••••••".to_string();
    }
    let prefix: String = chars.iter().take(4).collect();
    let suffix: String = chars[chars.len() - 4..].iter().collect();
    format!("{prefix}••••••••{suffix}")
}

pub fn get_pairing_token_info_for(
    platform: OsPlatform,
    env_paths: &BrowserPathEnv,
) -> Result<PairingTokenInfo, OnboardingError> {
    let path = pairing_token_path_for(platform, env_paths)?;
    let token = read_pairing_token_from(&path)?;
    let masked = token.as_deref().map(mask_pairing_token);
    Ok(PairingTokenInfo {
        available: token.is_some(),
        token,
        masked,
        token_path: Some(path.to_string_lossy().to_string()),
    })
}

pub fn get_pairing_token_info() -> Result<PairingTokenInfo, OnboardingError> {
    let env_paths = BrowserPathEnv::from_system();
    get_pairing_token_info_for(current_os_platform(), &env_paths)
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

fn is_valid_sidecar_dir(dir: &Path) -> bool {
    dir.join("pyproject.toml").is_file()
}

pub fn find_local_sidecar_dir_with(
    dev_dir: Option<&Path>,
    exe_dir: Option<&Path>,
    app_data_dir: Option<&Path>,
) -> Option<PathBuf> {
    if let Some(dir) = dev_dir.filter(|p| !p.as_os_str().is_empty()) {
        if is_valid_sidecar_dir(dir) {
            return Some(dir.to_path_buf());
        }
    }

    let mut bundled_candidates = Vec::new();
    if let Some(dir) = exe_dir.filter(|p| !p.as_os_str().is_empty()) {
        bundled_candidates.push(dir.join("asr-sidecar"));
        bundled_candidates.push(dir.join("runtime").join("asr-sidecar"));
        if dir.file_name() == Some(OsStr::new("MacOS")) {
            if let Some(contents_dir) = dir.parent() {
                bundled_candidates.push(contents_dir.join("Resources").join("asr-sidecar"));
            }
        }
    }

    if let Some(dir) = app_data_dir.filter(|p| !p.as_os_str().is_empty()) {
        bundled_candidates.push(dir.join("asr-sidecar"));
        bundled_candidates.push(dir.join("runtime").join("asr-sidecar"));
    }

    bundled_candidates
        .into_iter()
        .find(|candidate| is_valid_sidecar_dir(candidate))
}

pub fn find_local_sidecar_dir() -> Option<PathBuf> {
    let dev_dir = env::var_os(DEV_SIDECAR_DIR_ENV).map(PathBuf::from);
    let exe_dir = env::current_exe()
        .ok()
        .and_then(|exe| exe.parent().map(Path::to_path_buf));
    let app_data_dir =
        app_data_dir_for(current_os_platform(), &BrowserPathEnv::from_system()).ok();
    find_local_sidecar_dir_with(
        dev_dir.as_deref(),
        exe_dir.as_deref(),
        app_data_dir.as_deref(),
    )
}

fn binary_file_name(base: &str, platform: OsPlatform) -> String {
    if platform == OsPlatform::Windows {
        format!("{base}.exe")
    } else {
        base.to_string()
    }
}

fn bundled_search_roots(resource_dir: Option<&Path>, exe_dir: Option<&Path>) -> Vec<PathBuf> {
    let mut roots = Vec::new();
    if let Some(dir) = resource_dir.filter(|p| !p.as_os_str().is_empty()) {
        roots.push(dir.join("resources"));
        roots.push(dir.to_path_buf());
    }
    if let Some(dir) = exe_dir.filter(|p| !p.as_os_str().is_empty()) {
        roots.push(dir.join("resources"));
        roots.push(dir.to_path_buf());
        if dir.file_name() == Some(OsStr::new("MacOS")) {
            if let Some(contents_dir) = dir.parent() {
                let mac_resources = contents_dir.join("Resources");
                roots.push(mac_resources.join("resources"));
                roots.push(mac_resources);
            }
        }
    }
    roots
}

pub fn resolve_uv_binary_with(
    tool: &str,
    platform: OsPlatform,
    resource_dir: Option<&Path>,
    exe_dir: Option<&Path>,
    app_data_dir: Option<&Path>,
) -> ResolvedBinary {
    let bin_name = binary_file_name(tool, platform);

    for root in bundled_search_roots(resource_dir, exe_dir) {
        let candidate = root.join("bin").join(&bin_name);
        if candidate.is_file() {
            return ResolvedBinary {
                path: candidate,
                bundled: true,
            };
        }
    }

    if let Some(dir) = app_data_dir.filter(|p| !p.as_os_str().is_empty()) {
        let candidate = dir.join("bin").join(&bin_name);
        if candidate.is_file() {
            return ResolvedBinary {
                path: candidate,
                bundled: false,
            };
        }
    }

    ResolvedBinary {
        path: PathBuf::from(bin_name),
        bundled: false,
    }
}

pub fn find_bundled_sidecar_wheel_with(
    resource_dir: Option<&Path>,
    exe_dir: Option<&Path>,
    app_data_dir: Option<&Path>,
) -> Option<PathBuf> {
    let mut wheel_dirs = Vec::new();
    for root in bundled_search_roots(resource_dir, exe_dir) {
        wheel_dirs.push(root.join("wheel"));
    }
    if let Some(dir) = app_data_dir.filter(|p| !p.as_os_str().is_empty()) {
        wheel_dirs.push(dir.join("wheel"));
    }

    for wheel_dir in wheel_dirs {
        let Ok(entries) = fs::read_dir(&wheel_dir) else {
            continue;
        };
        let mut wheels: Vec<PathBuf> = entries
            .flatten()
            .map(|entry| entry.path())
            .filter(|path| {
                path.is_file()
                    && path.file_name().and_then(OsStr::to_str).is_some_and(|name| {
                        name.starts_with("pinyin_stream_sidecar-") && name.ends_with(".whl")
                    })
            })
            .collect();
        wheels.sort();
        if let Some(latest) = wheels.pop() {
            return Some(latest);
        }
    }
    None
}

pub fn sidecar_launch_command_with(
    local_sidecar_dir: Option<&Path>,
    platform: OsPlatform,
    resource_dir: Option<&Path>,
    exe_dir: Option<&Path>,
    app_data_dir: Option<&Path>,
) -> SidecarLaunchSpec {
    if let Some(dir) = local_sidecar_dir {
        let venv_python = if platform == OsPlatform::Windows {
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
                runtime_bundled: true,
            };
        }
        let uv_bin = resolve_uv_binary_with("uv", platform, resource_dir, exe_dir, app_data_dir);
        return SidecarLaunchSpec {
            program: uv_bin.path,
            args: vec![
                "run".to_string(),
                "--python".to_string(),
                UV_PYTHON_VERSION.to_string(),
                "python".to_string(),
                "-m".to_string(),
                "asr_sidecar".to_string(),
            ],
            working_dir: Some(dir.to_path_buf()),
            is_local: true,
            runtime_bundled: uv_bin.bundled,
        };
    }

    let uvx_bin = resolve_uv_binary_with("uvx", platform, resource_dir, exe_dir, app_data_dir);
    let source = find_bundled_sidecar_wheel_with(resource_dir, exe_dir, app_data_dir)
        .map(|wheel| wheel.to_string_lossy().to_string())
        .unwrap_or_else(|| UVX_SIDECAR_SOURCE.to_string());

    SidecarLaunchSpec {
        program: uvx_bin.path,
        args: vec![
            "--python".to_string(),
            UV_PYTHON_VERSION.to_string(),
            "--from".to_string(),
            source,
            "pinyin-stream".to_string(),
        ],
        working_dir: None,
        is_local: false,
        runtime_bundled: uvx_bin.bundled,
    }
}

pub fn sidecar_launch_command(local_sidecar_dir: Option<&Path>) -> SidecarLaunchSpec {
    sidecar_launch_command_with(local_sidecar_dir, current_os_platform(), None, None, None)
}

pub fn resolve_windows_explorer_from(system_root: Option<&OsStr>) -> PathBuf {
    let Some(root) = system_root.filter(|root| !root.is_empty()) else {
        return PathBuf::from("explorer.exe");
    };
    let raw = root.to_string_lossy();
    let trimmed = raw.trim().trim_end_matches(['\\', '/']);
    if trimmed.is_empty() {
        return PathBuf::from("explorer.exe");
    }
    PathBuf::from(format!(r"{trimmed}\explorer.exe"))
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

pub fn parse_sidecar_health(value: &Value) -> Option<SidecarHealthResponse> {
    let parsed: SidecarHealthResponse = serde_json::from_value(value.clone()).ok()?;
    if parsed.ok && parsed.service == SIDECAR_SERVICE_NAME {
        Some(parsed)
    } else {
        None
    }
}

pub fn parse_sidecar_probes(
    health: Option<&SidecarHealthResponse>,
    state_json: Option<&Value>,
) -> SidecarProbeSummary {
    let Some(health) = health else {
        return SidecarProbeSummary::default();
    };
    if !health.ok || health.service != SIDECAR_SERVICE_NAME {
        return SidecarProbeSummary::default();
    }

    let trimmed_version = health.version.trim();
    let version = if trimmed_version.is_empty() {
        None
    } else {
        Some(trimmed_version.to_string())
    };

    let dict_ready = state_json
        .and_then(|v| v.get("dict_ready"))
        .and_then(Value::as_bool)
        .unwrap_or(false);

    let status_obj = state_json.and_then(|v| v.get("status"));
    let model_name = status_obj
        .and_then(|s| s.get("model_name"))
        .and_then(Value::as_str)
        .map(ToString::to_string);
    let detail = status_obj
        .and_then(|s| s.get("detail"))
        .and_then(Value::as_str)
        .map(ToString::to_string);

    SidecarProbeSummary {
        running: true,
        version,
        schema_version: Some(health.schema_version),
        auth_required: health.auth_required,
        models_ready: health.models_ready,
        dict_ready,
        active_ws_clients: health.active_ws_clients,
        model_name,
        detail,
    }
}

pub async fn probe_sidecar_health_at(
    client: &reqwest::Client,
    base_url: &str,
) -> Option<SidecarHealthResponse> {
    let health_url = format!("{base_url}/health");
    let resp = client
        .get(&health_url)
        .timeout(Duration::from_millis(750))
        .send()
        .await
        .ok()?;
    if !resp.status().is_success() {
        return None;
    }
    let raw = resp.json::<Value>().await.ok()?;
    parse_sidecar_health(&raw)
}

pub async fn probe_sidecar_http_at(
    client: &reqwest::Client,
    base_url: &str,
    token: Option<&str>,
) -> SidecarProbeSummary {
    let Some(health) = probe_sidecar_health_at(client, base_url).await else {
        return SidecarProbeSummary::default();
    };

    let state_url = format!("{base_url}/state");
    let mut req = client.get(&state_url).timeout(Duration::from_millis(750));
    if let Some(auth_token) = token.filter(|t| !t.is_empty()) {
        req = req.bearer_auth(auth_token);
    }

    let state_json = match req.send().await {
        Ok(resp) if resp.status().is_success() => resp.json::<Value>().await.ok(),
        _ => None,
    };

    parse_sidecar_probes(Some(&health), state_json.as_ref())
}

pub async fn probe_sidecar_http(client: &reqwest::Client) -> SidecarProbeSummary {
    let token = read_pairing_token().ok().flatten();
    probe_sidecar_http_at(client, SIDECAR_BASE_URL, token.as_deref()).await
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

async fn pump_child_output<R>(mut reader: R, telemetry: Arc<Mutex<SidecarTelemetry>>)
where
    R: AsyncRead + Unpin,
{
    let mut chunk = [0u8; 2048];
    let mut pending = Vec::<u8>::new();

    loop {
        let read_result = poll_fn(|cx| {
            let mut buf = ReadBuf::new(&mut chunk);
            match Pin::new(&mut reader).poll_read(cx, &mut buf) {
                std::task::Poll::Ready(Ok(())) => std::task::Poll::Ready(Ok(buf.filled().len())),
                std::task::Poll::Ready(Err(err)) => std::task::Poll::Ready(Err(err)),
                std::task::Poll::Pending => std::task::Poll::Pending,
            }
        })
        .await;

        match read_result {
            Ok(0) => break,
            Ok(n) => {
                for &byte in &chunk[..n] {
                    if byte == b'\n' {
                        let line = String::from_utf8_lossy(&pending).to_string();
                        pending.clear();
                        if let Ok(mut guard) = telemetry.lock() {
                            guard.record_log_line(&line);
                        }
                    } else if pending.len() < MAX_LOG_LINE_CHARS * 4 {
                        pending.push(byte);
                    }
                }
            }
            Err(_) => break,
        }
    }

    if !pending.is_empty() {
        let line = String::from_utf8_lossy(&pending).to_string();
        if let Ok(mut guard) = telemetry.lock() {
            guard.record_log_line(&line);
        }
    }
}

fn prepend_path_dir(dir: &Path) -> Option<OsString> {
    let mut paths = vec![dir.to_path_buf()];
    if let Some(existing) = env::var_os("PATH") {
        paths.extend(env::split_paths(&existing));
    }
    env::join_paths(paths).ok()
}

pub struct SidecarProcessManager {
    lifecycle: tokio::sync::Mutex<()>,
    owned_child: Mutex<Option<Child>>,
    resource_dir: Mutex<Option<PathBuf>>,
    telemetry: Arc<Mutex<SidecarTelemetry>>,
}

impl Default for SidecarProcessManager {
    fn default() -> Self {
        Self::new()
    }
}

impl SidecarProcessManager {
    pub fn new() -> Self {
        Self {
            lifecycle: tokio::sync::Mutex::new(()),
            owned_child: Mutex::new(None),
            resource_dir: Mutex::new(None),
            telemetry: Arc::new(Mutex::new(SidecarTelemetry::default())),
        }
    }

    pub fn set_resource_dir(&self, dir: PathBuf) {
        if let Ok(mut guard) = self.resource_dir.lock() {
            *guard = Some(dir);
        }
    }

    pub fn resource_dir(&self) -> Option<PathBuf> {
        self.resource_dir.lock().ok().and_then(|guard| guard.clone())
    }

    pub fn telemetry_snapshot(&self) -> TelemetrySnapshot {
        self.telemetry
            .lock()
            .map(|guard| guard.snapshot())
            .unwrap_or_default()
    }

    pub fn is_runtime_bundled(&self) -> bool {
        let resource_dir = self.resource_dir();
        let exe_dir = env::current_exe()
            .ok()
            .and_then(|exe| exe.parent().map(Path::to_path_buf));
        let app_data_dir =
            app_data_dir_for(current_os_platform(), &BrowserPathEnv::from_system()).ok();
        let uvx_bin = resolve_uv_binary_with(
            "uvx",
            current_os_platform(),
            resource_dir.as_deref(),
            exe_dir.as_deref(),
            app_data_dir.as_deref(),
        );
        if uvx_bin.bundled {
            return true;
        }
        resolve_uv_binary_with(
            "uv",
            current_os_platform(),
            resource_dir.as_deref(),
            exe_dir.as_deref(),
            app_data_dir.as_deref(),
        )
        .bundled
    }

    fn resolve_launch_spec(&self) -> SidecarLaunchSpec {
        let local_dir = find_local_sidecar_dir();
        let resource_dir = self.resource_dir();
        let exe_dir = env::current_exe()
            .ok()
            .and_then(|exe| exe.parent().map(Path::to_path_buf));
        let app_data_dir =
            app_data_dir_for(current_os_platform(), &BrowserPathEnv::from_system()).ok();
        sidecar_launch_command_with(
            local_dir.as_deref(),
            current_os_platform(),
            resource_dir.as_deref(),
            exe_dir.as_deref(),
            app_data_dir.as_deref(),
        )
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

    fn take_owned_child(&self) -> Result<Option<Child>, OnboardingError> {
        let mut guard = self
            .owned_child
            .lock()
            .map_err(|_| OnboardingError::StateLockPoisoned)?;
        Ok(guard.take())
    }

    fn store_owned_child(&self, child: Child) -> Result<(), OnboardingError> {
        let mut guard = self
            .owned_child
            .lock()
            .map_err(|_| OnboardingError::StateLockPoisoned)?;
        *guard = Some(child);
        Ok(())
    }

    async fn start_locked(
        &self,
        client: &reqwest::Client,
        base_url: &str,
        spec: &SidecarLaunchSpec,
        poll_interval: Duration,
        startup_timeout: Duration,
    ) -> Result<SidecarStartOutcome, OnboardingError> {
        if self.has_owned_child() {
            return Ok(SidecarStartOutcome::AlreadyRunningOwned);
        }

        if let Some(health) = probe_sidecar_health_at(client, base_url).await {
            if let Ok(mut guard) = self.telemetry.lock() {
                guard.mark_health_phase(health.models_ready);
            }
            return Ok(SidecarStartOutcome::AlreadyRunningExternal);
        }

        if let Ok(mut guard) = self.telemetry.lock() {
            guard.begin_start(spec.is_local);
        }

        let mut cmd = TokioCommand::new(&spec.program);
        cmd.args(&spec.args)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        if let Some(dir) = &spec.working_dir {
            cmd.current_dir(dir);
        }
        if spec.runtime_bundled {
            if let Some(bin_dir) = spec.program.parent() {
                if let Some(joined) = prepend_path_dir(bin_dir) {
                    cmd.env("PATH", joined);
                }
            }
        }
        configure_tokio_windows_no_window(&mut cmd);

        let mut child = match cmd.spawn() {
            Ok(child) => child,
            Err(err) => {
                let message = format!(
                    "Failed to launch {} ({err}). Reinstall PinyinStream or verify the bundled uv runtime.",
                    spec.program.display()
                );
                if let Ok(mut guard) = self.telemetry.lock() {
                    guard.mark_error(message);
                }
                return Err(OnboardingError::Io(err));
            }
        };

        if let Some(stdout) = child.stdout.take() {
            tokio::spawn(pump_child_output(stdout, Arc::clone(&self.telemetry)));
        }
        if let Some(stderr) = child.stderr.take() {
            tokio::spawn(pump_child_output(stderr, Arc::clone(&self.telemetry)));
        }

        let deadline = tokio::time::Instant::now() + startup_timeout;

        loop {
            if let Some(status) = child.try_wait()? {
                tokio::time::sleep(Duration::from_millis(50)).await;
                let detail = self
                    .telemetry
                    .lock()
                    .ok()
                    .and_then(|guard| guard.logs.last_line().map(ToString::to_string));
                let message = match detail {
                    Some(last) => format!("Sidecar exited before becoming ready ({status}): {last}"),
                    None => format!("Sidecar exited before becoming ready ({status})."),
                };
                if let Ok(mut guard) = self.telemetry.lock() {
                    guard.mark_error(message);
                }
                return Err(OnboardingError::SidecarExitedEarly {
                    status: status.to_string(),
                });
            }

            if let Some(health) = probe_sidecar_health_at(client, base_url).await {
                self.store_owned_child(child)?;
                if let Ok(mut guard) = self.telemetry.lock() {
                    guard.mark_health_phase(health.models_ready);
                }
                return Ok(if spec.is_local {
                    SidecarStartOutcome::StartedLocal
                } else {
                    SidecarStartOutcome::StartedUvx
                });
            }

            if tokio::time::Instant::now() >= deadline {
                if let Err(err) = child.start_kill() {
                    if !matches!(child.try_wait(), Ok(Some(_))) {
                        let _ = self.store_owned_child(child);
                        let msg = format!("Sidecar startup timed out and could not be stopped: {err}");
                        if let Ok(mut guard) = self.telemetry.lock() {
                            guard.mark_error(msg);
                        }
                        return Err(OnboardingError::SidecarKillFailed(err.to_string()));
                    }
                } else {
                    let _ = tokio::time::timeout(Duration::from_secs(2), child.wait()).await;
                }
                if let Ok(mut guard) = self.telemetry.lock() {
                    guard.mark_error(
                        "Timed out waiting for local sidecar on 127.0.0.1:8766. Check your network connection or inspect startup logs below.".to_string(),
                    );
                }
                return Err(OnboardingError::SidecarStartupTimeout);
            }

            tokio::time::sleep(poll_interval).await;
        }
    }

    async fn stop_owned_locked(
        &self,
        stop_timeout: Duration,
    ) -> Result<SidecarStopOutcome, OnboardingError> {
        let Some(mut child) = self.take_owned_child()? else {
            return Ok(SidecarStopOutcome::NotRunning);
        };

        if child.try_wait()?.is_some() {
            if let Ok(mut guard) = self.telemetry.lock() {
                guard.mark_idle();
            }
            return Ok(SidecarStopOutcome::NotRunning);
        }

        if let Err(kill_err) = child.start_kill() {
            if matches!(child.try_wait(), Ok(Some(_))) {
                if let Ok(mut guard) = self.telemetry.lock() {
                    guard.mark_idle();
                }
                return Ok(SidecarStopOutcome::NotRunning);
            }
            self.store_owned_child(child)?;
            return Err(OnboardingError::SidecarKillFailed(kill_err.to_string()));
        }

        match tokio::time::timeout(stop_timeout, child.wait()).await {
            Ok(Ok(_status)) => {
                if let Ok(mut guard) = self.telemetry.lock() {
                    guard.mark_idle();
                }
                Ok(SidecarStopOutcome::StoppedOwned)
            }
            Ok(Err(wait_err)) => Err(OnboardingError::Io(wait_err)),
            Err(_elapsed) => {
                self.store_owned_child(child)?;
                Err(OnboardingError::SidecarStopTimeout)
            }
        }
    }

    pub async fn start(
        &self,
        client: &reqwest::Client,
    ) -> Result<SidecarStartOutcome, OnboardingError> {
        let _guard = self.lifecycle.lock().await;
        let spec = self.resolve_launch_spec();
        self.start_locked(
            client,
            SIDECAR_BASE_URL,
            &spec,
            SIDECAR_POLL_INTERVAL,
            SIDECAR_STARTUP_TIMEOUT,
        )
        .await
    }

    pub fn stop_owned_sync(&self) -> Result<SidecarStopOutcome, OnboardingError> {
        let Some(mut child) = self.take_owned_child()? else {
            return Ok(SidecarStopOutcome::NotRunning);
        };

        if child.try_wait()?.is_some() {
            if let Ok(mut guard) = self.telemetry.lock() {
                guard.mark_idle();
            }
            return Ok(SidecarStopOutcome::NotRunning);
        }

        if let Err(kill_err) = child.start_kill() {
            if matches!(child.try_wait(), Ok(Some(_))) {
                if let Ok(mut guard) = self.telemetry.lock() {
                    guard.mark_idle();
                }
                return Ok(SidecarStopOutcome::NotRunning);
            }
            self.store_owned_child(child)?;
            return Err(OnboardingError::SidecarKillFailed(kill_err.to_string()));
        }

        if let Ok(mut guard) = self.telemetry.lock() {
            guard.mark_idle();
        }
        Ok(SidecarStopOutcome::StoppedOwned)
    }

    pub async fn stop_if_owned(
        &self,
        client: &reqwest::Client,
    ) -> Result<SidecarStopOutcome, OnboardingError> {
        let _guard = self.lifecycle.lock().await;
        let outcome = self.stop_owned_locked(SIDECAR_STOP_TIMEOUT).await?;
        if outcome == SidecarStopOutcome::StoppedOwned {
            return Ok(outcome);
        }
        if probe_sidecar_health_at(client, SIDECAR_BASE_URL)
            .await
            .is_some()
        {
            return Ok(SidecarStopOutcome::ExternalUntouched);
        }
        Ok(SidecarStopOutcome::NotRunning)
    }

    pub async fn restart(
        &self,
        client: &reqwest::Client,
    ) -> Result<SidecarStartOutcome, OnboardingError> {
        let _guard = self.lifecycle.lock().await;
        self.stop_owned_locked(SIDECAR_STOP_TIMEOUT).await?;
        let spec = self.resolve_launch_spec();
        self.start_locked(
            client,
            SIDECAR_BASE_URL,
            &spec,
            SIDECAR_POLL_INTERVAL,
            SIDECAR_STARTUP_TIMEOUT,
        )
        .await
    }
}

pub async fn collect_setup_status(
    client: &reqwest::Client,
    sidecar: &SidecarProcessManager,
) -> SetupStatus {
    let token = read_pairing_token().ok().flatten();
    let pairing_token_available = token.is_some();

    let (probe, anki_connected) = tokio::join!(
        probe_sidecar_http_at(client, SIDECAR_BASE_URL, token.as_deref()),
        probe_anki_connect(client),
    );

    let telemetry = sidecar.telemetry_snapshot();
    let (startup_phase, last_error) = if probe.running {
        (
            if probe.models_ready {
                StartupPhase::Ready
            } else {
                StartupPhase::DownloadingModels
            },
            None,
        )
    } else if telemetry.startup_phase == StartupPhase::Ready {
        (StartupPhase::Idle, telemetry.last_error)
    } else {
        (telemetry.startup_phase, telemetry.last_error)
    };

    SetupStatus {
        sidecar_running: probe.running,
        sidecar_version: probe.version,
        sidecar_schema_version: probe.schema_version,
        auth_required: probe.auth_required,
        pairing_token_available,
        models_ready: probe.models_ready,
        dict_ready: probe.dict_ready,
        active_ws_clients: probe.active_ws_clients,
        anki_connected,
        nvidia_gpu_detected: detect_nvidia_gpu(),
        installed_browsers: detect_browsers(),
        os_platform: current_os_platform(),
        sidecar_model: probe.model_name,
        sidecar_detail: probe.detail,
        sidecar_owned: sidecar.has_owned_child(),
        runtime_bundled: sidecar.is_runtime_bundled(),
        startup_phase,
        last_error,
        last_log_tail: telemetry.last_log_tail,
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
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::Arc;
    use std::time::{SystemTime, UNIX_EPOCH};

    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    use tokio::net::TcpListener;

    use super::*;

    fn unique_temp_dir(label: &str) -> PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let dir = env::temp_dir().join(format!(
            "pinyinstream-{label}-{}-{nanos}",
            std::process::id()
        ));
        let _ = fs::create_dir_all(&dir);
        dir
    }

    async fn spawn_mock_http_server(
        health_body: String,
        state_body: String,
        expected_bearer: Option<String>,
    ) -> (String, tokio::task::JoinHandle<()>) {
        let listener = match TcpListener::bind("127.0.0.1:0").await {
            Ok(l) => l,
            Err(err) => panic!("bind mock server failed: {err}"),
        };
        let addr = match listener.local_addr() {
            Ok(a) => a,
            Err(err) => panic!("local_addr failed: {err}"),
        };
        let base_url = format!("http://{addr}");

        let handle = tokio::spawn(async move {
            loop {
                let Ok((mut socket, _)) = listener.accept().await else {
                    break;
                };
                let health = health_body.clone();
                let state = state_body.clone();
                let bearer = expected_bearer.clone();
                tokio::spawn(async move {
                    let mut buf = [0u8; 4096];
                    let Ok(n) = socket.read(&mut buf).await else {
                        return;
                    };
                    let req = String::from_utf8_lossy(&buf[..n]);
                    let first_line = req.lines().next().unwrap_or("");
                    let (status_line, body) = if first_line.starts_with("GET /health ") {
                        ("HTTP/1.1 200 OK", health)
                    } else if first_line.starts_with("GET /state ") {
                        let authorized = match bearer.as_deref() {
                            Some(tok) => req
                                .lines()
                                .any(|line| line.eq_ignore_ascii_case(&format!("authorization: bearer {tok}"))),
                            None => true,
                        };
                        if authorized {
                            ("HTTP/1.1 200 OK", state)
                        } else {
                            ("HTTP/1.1 401 Unauthorized", "{\"error\":\"unauthorized\"}".to_string())
                        }
                    } else {
                        ("HTTP/1.1 404 Not Found", "{}".to_string())
                    };
                    let response = format!(
                        "{status_line}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
                        body.len()
                    );
                    let _ = socket.write_all(response.as_bytes()).await;
                });
            }
        });

        (base_url, handle)
    }

    fn sleeping_command_spec() -> SidecarLaunchSpec {
        if cfg!(target_os = "windows") {
            SidecarLaunchSpec {
                program: PathBuf::from("powershell.exe"),
                args: vec![
                    "-NoProfile".to_string(),
                    "-Command".to_string(),
                    "Start-Sleep -Seconds 30".to_string(),
                ],
                working_dir: None,
                is_local: true,
                runtime_bundled: false,
            }
        } else {
            SidecarLaunchSpec {
                program: PathBuf::from("sleep"),
                args: vec!["30".to_string()],
                working_dir: None,
                is_local: true,
                runtime_bundled: false,
            }
        }
    }

    fn failing_command_spec() -> SidecarLaunchSpec {
        if cfg!(target_os = "windows") {
            SidecarLaunchSpec {
                program: PathBuf::from("cmd.exe"),
                args: vec![
                    "/C".to_string(),
                    "echo fatal-bootstrap-error 1>&2 && exit /b 7".to_string(),
                ],
                working_dir: None,
                is_local: true,
                runtime_bundled: false,
            }
        } else {
            SidecarLaunchSpec {
                program: PathBuf::from("sh"),
                args: vec![
                    "-c".to_string(),
                    "echo fatal-bootstrap-error >&2; exit 7".to_string(),
                ],
                working_dir: None,
                is_local: true,
                runtime_bundled: false,
            }
        }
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
    fn pairing_token_paths_match_os_appdata_conventions() {
        let env_paths = BrowserPathEnv {
            program_files: None,
            program_files_x86: None,
            local_app_data: Some(PathBuf::from(r"C:\Users\dev\AppData\Local")),
            xdg_data_home: Some(PathBuf::from("/custom/xdg")),
            home: Some(PathBuf::from("/Users/dev")),
        };

        assert_eq!(
            pairing_token_path_for(OsPlatform::Windows, &env_paths).ok(),
            Some(PathBuf::from(r"C:\Users\dev\AppData\Local").join("PinyinStream").join("auth.token"))
        );
        assert_eq!(
            pairing_token_path_for(OsPlatform::MacOs, &env_paths).ok(),
            Some(
                PathBuf::from("/Users/dev")
                    .join("Library")
                    .join("Application Support")
                    .join("PinyinStream")
                    .join("auth.token")
            )
        );
        assert_eq!(
            pairing_token_path_for(OsPlatform::Linux, &env_paths).ok(),
            Some(PathBuf::from("/custom/xdg").join("pinyinstream").join("auth.token"))
        );

        let linux_default_env = BrowserPathEnv {
            xdg_data_home: None,
            ..env_paths
        };
        assert_eq!(
            pairing_token_path_for(OsPlatform::Linux, &linux_default_env).ok(),
            Some(
                PathBuf::from("/Users/dev")
                    .join(".local")
                    .join("share")
                    .join("pinyinstream")
                    .join("auth.token")
            )
        );
    }

    #[test]
    fn pairing_token_reader_and_masker_handle_valid_missing_and_malformed_files() {
        let dir = unique_temp_dir("token");
        let token_path = dir.join("auth.token");

        assert_eq!(read_pairing_token_from(&token_path).ok(), Some(None));

        let _ = fs::write(&token_path, "  secret-token-1234567890  \n");
        assert_eq!(
            read_pairing_token_from(&token_path).ok(),
            Some(Some("secret-token-1234567890".to_string()))
        );
        assert_eq!(
            mask_pairing_token("secret-token-1234567890"),
            "secr••••••••7890"
        );
        assert_eq!(mask_pairing_token("short"), "••••••••");

        let _ = fs::write(&token_path, "bad token with space\n");
        assert_eq!(read_pairing_token_from(&token_path).ok(), Some(None));

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn find_local_sidecar_dir_uses_only_dev_env_exe_bundle_or_appdata() {
        let root = unique_temp_dir("sidecar-resolve");
        let dev_sidecar = root.join("dev-sidecar");
        let exe_dir = root.join("bin");
        let bundled_sidecar = exe_dir.join("asr-sidecar");
        let app_data_dir = root.join("appdata");
        let appdata_sidecar = app_data_dir.join("asr-sidecar");

        let _ = fs::create_dir_all(&dev_sidecar);
        let _ = fs::create_dir_all(&bundled_sidecar);
        let _ = fs::create_dir_all(&appdata_sidecar);
        let _ = fs::write(dev_sidecar.join("pyproject.toml"), "[project]\nname='s'\n");
        let _ = fs::write(bundled_sidecar.join("pyproject.toml"), "[project]\nname='s'\n");
        let _ = fs::write(appdata_sidecar.join("pyproject.toml"), "[project]\nname='s'\n");

        assert_eq!(
            find_local_sidecar_dir_with(Some(&dev_sidecar), Some(&exe_dir), Some(&app_data_dir)),
            Some(dev_sidecar.clone())
        );
        assert_eq!(
            find_local_sidecar_dir_with(None, Some(&exe_dir), Some(&app_data_dir)),
            Some(bundled_sidecar.clone())
        );
        assert_eq!(
            find_local_sidecar_dir_with(None, Some(&root.join("other-exe")), Some(&app_data_dir)),
            Some(appdata_sidecar.clone())
        );
        assert_eq!(
            find_local_sidecar_dir_with(None, Some(&root.join("other-exe")), None),
            None
        );

        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn detect_browsers_serializes_cleanly_across_platforms() {
        let env_paths = BrowserPathEnv {
            program_files: Some(PathBuf::from(r"C:\Program Files")),
            program_files_x86: Some(PathBuf::from(r"C:\Program Files (x86)")),
            local_app_data: Some(PathBuf::from(r"C:\Users\dev\AppData\Local")),
            xdg_data_home: None,
            home: Some(PathBuf::from("/Users/dev")),
        };

        let mac_browsers = detect_browsers_with_probe(OsPlatform::MacOs, &env_paths, |path| {
            let s = path.to_string_lossy();
            s.ends_with("Firefox.app") || s.ends_with("Brave Browser.app")
        });
        assert_eq!(mac_browsers.len(), 2);
        assert_eq!(mac_browsers[0].kind, BrowserKind::Firefox);
        assert_eq!(mac_browsers[1].kind, BrowserKind::Brave);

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
        assert_eq!(status.sidecar_version, None);
        assert_eq!(status.active_ws_clients, 0);
        assert!(!status.anki_connected);
        let serialized = serde_json::to_value(&status);
        assert!(serialized.is_ok());
        if let Ok(val) = serialized {
            assert_eq!(val["sidecar_running"], false);
            assert_eq!(val["dict_ready"], false);
            assert_eq!(val["models_ready"], false);
            assert_eq!(val["active_ws_clients"], 0);
        }
    }

    #[test]
    fn parse_sidecar_health_and_probes_are_strict_and_truthful() {
        let valid_health_json = serde_json::json!({
            "ok": true,
            "service": "pinyin-stream-sidecar",
            "version": "3.3.0",
            "schema_version": 2,
            "auth_required": true,
            "models_ready": true,
            "active_ws_clients": 0
        });
        let valid_health = parse_sidecar_health(&valid_health_json);
        assert!(valid_health.is_some());

        let stale_state = serde_json::json!({
            "seq": 99,
            "status": {
                "state": "ready",
                "model_name": "SenseVoiceSmall-int8",
                "detail": "Ready"
            },
            "lookahead_status": {
                "episode_key": "old-episode-01"
            },
            "lookahead_cues_count": 42,
            "tab_audio_active": true,
            "dict_ready": true
        });

        let summary = parse_sidecar_probes(valid_health.as_ref(), Some(&stale_state));
        assert!(summary.running);
        assert_eq!(summary.version.as_deref(), Some("3.3.0"));
        assert_eq!(summary.schema_version, Some(2));
        assert!(summary.auth_required);
        assert!(summary.models_ready);
        assert!(summary.dict_ready);
        assert_eq!(summary.active_ws_clients, 0);
        assert_eq!(summary.model_name.as_deref(), Some("SenseVoiceSmall-int8"));

        let wrong_service = serde_json::json!({
            "ok": true,
            "service": "some-other-service",
            "version": "1.0.0",
            "schema_version": 1,
            "auth_required": false,
            "models_ready": true,
            "active_ws_clients": 3
        });
        assert!(parse_sidecar_health(&wrong_service).is_none());

        let missing_fields = serde_json::json!({
            "ok": true,
            "service": "pinyin-stream-sidecar"
        });
        assert!(parse_sidecar_health(&missing_fields).is_none());

        let empty_version = SidecarHealthResponse {
            ok: true,
            service: SIDECAR_SERVICE_NAME.to_string(),
            version: "".to_string(),
            schema_version: 2,
            auth_required: true,
            models_ready: false,
            active_ws_clients: 2,
        };
        let empty_ver_summary = parse_sidecar_probes(Some(&empty_version), None);
        assert!(empty_ver_summary.running);
        assert_eq!(empty_ver_summary.version, None);
        assert_eq!(empty_ver_summary.active_ws_clients, 2);
        assert!(!empty_ver_summary.models_ready);

        let offline = parse_sidecar_probes(None, Some(&stale_state));
        assert!(!offline.running);
        assert_eq!(offline.version, None);
        assert_eq!(offline.active_ws_clients, 0);
    }

    #[test]
    fn sidecar_launch_command_uses_zero_git_https_archive_fallback() {
        let spec = sidecar_launch_command(None);
        assert!(!spec.is_local);
        assert!(!spec.runtime_bundled);
        let expected_prog = if cfg!(target_os = "windows") {
            PathBuf::from("uvx.exe")
        } else {
            PathBuf::from("uvx")
        };
        assert_eq!(spec.program, expected_prog);
        assert_eq!(spec.args[0], "--python");
        assert_eq!(spec.args[1], "3.12");
        assert_eq!(spec.args[2], "--from");
        assert_eq!(
            spec.args[3],
            "https://github.com/maz00z/pinyin-stream/archive/refs/tags/v3.3.0.tar.gz#subdirectory=asr-sidecar"
        );
        assert!(!spec.args[3].starts_with("git+"));
        assert_eq!(spec.args[4], "pinyin-stream");
    }

    #[test]
    fn resolve_uv_binary_enforces_bundled_then_appdata_then_path_priority() {
        let root = unique_temp_dir("uv-resolve");
        let resource_dir = root.join("res");
        let app_data_dir = root.join("appdata");
        let bundled_uvx = resource_dir.join("resources").join("bin").join("uvx.exe");
        let appdata_uvx = app_data_dir.join("bin").join("uvx.exe");

        let _ = fs::create_dir_all(resource_dir.join("resources").join("bin"));
        let _ = fs::create_dir_all(app_data_dir.join("bin"));
        let _ = fs::write(&bundled_uvx, b"bundled");
        let _ = fs::write(&appdata_uvx, b"appdata");

        let r1 = resolve_uv_binary_with(
            "uvx",
            OsPlatform::Windows,
            Some(&resource_dir),
            None,
            Some(&app_data_dir),
        );
        assert_eq!(r1.path, bundled_uvx);
        assert!(r1.bundled);

        let r2 = resolve_uv_binary_with(
            "uvx",
            OsPlatform::Windows,
            Some(&root.join("empty-res")),
            None,
            Some(&app_data_dir),
        );
        assert_eq!(r2.path, appdata_uvx);
        assert!(!r2.bundled);

        let r3 = resolve_uv_binary_with(
            "uvx",
            OsPlatform::Windows,
            Some(&root.join("empty-res")),
            None,
            Some(&root.join("empty-appdata")),
        );
        assert_eq!(r3.path, PathBuf::from("uvx.exe"));
        assert!(!r3.bundled);

        let r_mac = resolve_uv_binary_with("uv", OsPlatform::MacOs, None, None, None);
        assert_eq!(r_mac.path, PathBuf::from("uv"));
        assert!(!r_mac.bundled);

        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn sidecar_launch_command_prefers_bundled_uvx_and_bundled_wheel_without_git() {
        let root = unique_temp_dir("bundled-wheel");
        let resource_dir = root.join("res");
        let bundled_uvx = resource_dir.join("resources").join("bin").join("uvx.exe");
        let wheel_path = resource_dir
            .join("resources")
            .join("wheel")
            .join("pinyin_stream_sidecar-3.3.0-py3-none-any.whl");

        let _ = fs::create_dir_all(resource_dir.join("resources").join("bin"));
        let _ = fs::create_dir_all(resource_dir.join("resources").join("wheel"));
        let _ = fs::write(&bundled_uvx, b"uvx");
        let _ = fs::write(&wheel_path, b"whl");

        let spec = sidecar_launch_command_with(
            None,
            OsPlatform::Windows,
            Some(&resource_dir),
            None,
            None,
        );
        assert!(!spec.is_local);
        assert!(spec.runtime_bundled);
        assert_eq!(spec.program, bundled_uvx);
        assert_eq!(
            spec.args,
            vec![
                "--python".to_string(),
                "3.12".to_string(),
                "--from".to_string(),
                wheel_path.to_string_lossy().to_string(),
                "pinyin-stream".to_string(),
            ]
        );
        assert!(spec.args.iter().all(|arg| !arg.contains("git+")));

        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn log_ring_buffer_caps_at_40_lines_and_classifies_startup_phases() {
        let mut ring = LogRingBuffer::new(MAX_LOG_TAIL_LINES);
        for idx in 0..55 {
            ring.push_line(&format!("progress-a\rline-{idx}"));
        }
        let lines = ring.as_vec();
        assert_eq!(lines.len(), 40);
        assert_eq!(lines.first().map(String::as_str), Some("line-15"));
        assert_eq!(lines.last().map(String::as_str), Some("line-54"));

        let mut phase = StartupPhase::Idle;
        phase = classify_startup_phase("Downloading cpython-3.12.9", phase);
        assert_eq!(phase, StartupPhase::BootstrappingRuntime);
        phase = classify_startup_phase(
            "[asr-sidecar] Downloading https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx",
            phase,
        );
        assert_eq!(phase, StartupPhase::DownloadingModels);
        phase = classify_startup_phase("Installed 1 package in 20ms", phase);
        assert_eq!(phase, StartupPhase::DownloadingModels);
        phase = classify_startup_phase(
            "[asr-sidecar] Server ready at ws://127.0.0.1:8766",
            phase,
        );
        assert_eq!(phase, StartupPhase::StartingServer);
    }

    #[tokio::test]
    async fn probe_sidecar_http_sends_bearer_token_and_reads_strict_health() {
        let health_body = serde_json::json!({
            "ok": true,
            "service": "pinyin-stream-sidecar",
            "version": "3.3.0",
            "schema_version": 2,
            "auth_required": true,
            "models_ready": true,
            "active_ws_clients": 2
        })
        .to_string();
        let state_body = serde_json::json!({
            "dict_ready": true,
            "status": {
                "state": "ready",
                "model_name": "SenseVoiceSmall-int8",
                "detail": "Listening"
            }
        })
        .to_string();

        let (base_url, server_task) = spawn_mock_http_server(
            health_body,
            state_body,
            Some("tok-xyz-987654".to_string()),
        )
        .await;

        let client = reqwest::Client::new();
        let authed = probe_sidecar_http_at(&client, &base_url, Some("tok-xyz-987654")).await;
        assert!(authed.running);
        assert_eq!(authed.version.as_deref(), Some("3.3.0"));
        assert_eq!(authed.active_ws_clients, 2);
        assert!(authed.dict_ready);
        assert_eq!(authed.model_name.as_deref(), Some("SenseVoiceSmall-int8"));

        let unauthed = probe_sidecar_http_at(&client, &base_url, Some("wrong-token")).await;
        assert!(unauthed.running);
        assert_eq!(unauthed.active_ws_clients, 2);
        assert!(!unauthed.dict_ready);

        server_task.abort();
    }

    #[tokio::test]
    async fn sidecar_start_detects_early_process_exit_and_never_claims_success() {
        let listener = match TcpListener::bind("127.0.0.1:0").await {
            Ok(l) => l,
            Err(err) => panic!("bind unused port failed: {err}"),
        };
        let unused_addr = match listener.local_addr() {
            Ok(a) => a,
            Err(err) => panic!("local_addr failed: {err}"),
        };
        drop(listener);
        let dead_base_url = format!("http://{unused_addr}");

        let manager = SidecarProcessManager::new();
        let client = reqwest::Client::new();
        let spec = failing_command_spec();
        let result = manager
            .start_locked(
                &client,
                &dead_base_url,
                &spec,
                Duration::from_millis(25),
                Duration::from_secs(2),
            )
            .await;

        assert!(matches!(result, Err(OnboardingError::SidecarExitedEarly { .. })));
        assert!(!manager.has_owned_child());
        let snap = manager.telemetry_snapshot();
        assert_eq!(snap.startup_phase, StartupPhase::Error);
        assert!(snap
            .last_error
            .as_deref()
            .is_some_and(|msg| msg.contains("fatal-bootstrap-error")));
        assert!(snap
            .last_log_tail
            .iter()
            .any(|line| line.contains("fatal-bootstrap-error")));
    }

    #[tokio::test]
    async fn sidecar_spawn_missing_binary_propagates_actionable_error_telemetry() {
        let listener = match TcpListener::bind("127.0.0.1:0").await {
            Ok(l) => l,
            Err(err) => panic!("bind unused port failed: {err}"),
        };
        let unused_addr = match listener.local_addr() {
            Ok(a) => a,
            Err(err) => panic!("local_addr failed: {err}"),
        };
        drop(listener);
        let dead_base_url = format!("http://{unused_addr}");

        let manager = SidecarProcessManager::new();
        let client = reqwest::Client::new();
        let missing_spec = SidecarLaunchSpec {
            program: PathBuf::from("definitely-missing-pinyinstream-uvx-binary"),
            args: vec!["--version".to_string()],
            working_dir: None,
            is_local: false,
            runtime_bundled: false,
        };
        let result = manager
            .start_locked(
                &client,
                &dead_base_url,
                &missing_spec,
                Duration::from_millis(25),
                Duration::from_secs(2),
            )
            .await;

        assert!(matches!(result, Err(OnboardingError::Io(_))));
        let snap = manager.telemetry_snapshot();
        assert_eq!(snap.startup_phase, StartupPhase::Error);
        assert!(snap
            .last_error
            .as_deref()
            .is_some_and(|msg| msg.contains("Failed to launch")));
    }

    #[tokio::test]
    async fn sidecar_lifecycle_polls_health_serializes_concurrent_starts_and_awaits_stop() {
        let health_calls = Arc::new(AtomicUsize::new(0));
        let listener = match TcpListener::bind("127.0.0.1:0").await {
            Ok(l) => l,
            Err(err) => panic!("bind mock server failed: {err}"),
        };
        let addr = match listener.local_addr() {
            Ok(a) => a,
            Err(err) => panic!("local_addr failed: {err}"),
        };
        let base_url = format!("http://{addr}");
        let calls_clone = Arc::clone(&health_calls);

        let server_task = tokio::spawn(async move {
            loop {
                let Ok((mut socket, _)) = listener.accept().await else {
                    break;
                };
                let counter = Arc::clone(&calls_clone);
                tokio::spawn(async move {
                    let mut buf = [0u8; 1024];
                    let _ = socket.read(&mut buf).await;
                    let n = counter.fetch_add(1, Ordering::SeqCst);
                    let (status_line, body) = if n < 2 {
                        ("HTTP/1.1 503 Service Unavailable", "{}".to_string())
                    } else {
                        (
                            "HTTP/1.1 200 OK",
                            serde_json::json!({
                                "ok": true,
                                "service": "pinyin-stream-sidecar",
                                "version": "3.3.0",
                                "schema_version": 2,
                                "auth_required": true,
                                "models_ready": true,
                                "active_ws_clients": 0
                            })
                            .to_string(),
                        )
                    };
                    let response = format!(
                        "{status_line}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
                        body.len()
                    );
                    let _ = socket.write_all(response.as_bytes()).await;
                });
            }
        });

        let manager = Arc::new(SidecarProcessManager::new());
        let client = reqwest::Client::new();
        let spec = sleeping_command_spec();

        let m1 = Arc::clone(&manager);
        let c1 = client.clone();
        let u1 = base_url.clone();
        let s1 = spec.clone();

        let m2 = Arc::clone(&manager);
        let c2 = client.clone();
        let u2 = base_url.clone();
        let s2 = spec.clone();

        let (r1, r2) = tokio::join!(
            async move {
                let _guard = m1.lifecycle.lock().await;
                m1.start_locked(
                    &c1,
                    &u1,
                    &s1,
                    Duration::from_millis(30),
                    Duration::from_secs(5),
                )
                .await
            },
            async move {
                let _guard = m2.lifecycle.lock().await;
                m2.start_locked(
                    &c2,
                    &u2,
                    &s2,
                    Duration::from_millis(30),
                    Duration::from_secs(5),
                )
                .await
            }
        );

        let outcomes = [r1.ok(), r2.ok()];
        assert!(outcomes.contains(&Some(SidecarStartOutcome::StartedLocal)));
        assert!(outcomes.contains(&Some(SidecarStartOutcome::AlreadyRunningOwned)));
        assert!(manager.has_owned_child());

        let stopped = {
            let _guard = manager.lifecycle.lock().await;
            manager.stop_owned_locked(Duration::from_secs(5)).await
        };
        assert_eq!(stopped.ok(), Some(SidecarStopOutcome::StoppedOwned));
        assert!(!manager.has_owned_child());

        server_task.abort();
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
    fn windows_explorer_resolver_uses_system_root_with_safe_fallback() {
        assert_eq!(
            resolve_windows_explorer_from(Some(OsStr::new(r"D:\Windows"))),
            PathBuf::from(r"D:\Windows\explorer.exe")
        );
        assert_eq!(
            resolve_windows_explorer_from(Some(OsStr::new(r"D:\Windows\"))),
            PathBuf::from(r"D:\Windows\explorer.exe")
        );
        assert_eq!(
            resolve_windows_explorer_from(Some(OsStr::new(r"D:\Windows/"))),
            PathBuf::from(r"D:\Windows\explorer.exe")
        );
        assert_eq!(
            resolve_windows_explorer_from(Some(OsStr::new(""))),
            PathBuf::from("explorer.exe")
        );
        assert_eq!(
            resolve_windows_explorer_from(Some(OsStr::new("   "))),
            PathBuf::from("explorer.exe")
        );
        assert_eq!(
            resolve_windows_explorer_from(None),
            PathBuf::from("explorer.exe")
        );
    }
}
