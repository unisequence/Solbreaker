#![cfg_attr(windows, windows_subsystem = "windows")]
#![cfg_attr(not(windows), allow(dead_code))]

use std::path::{Path, PathBuf};

const RELEASES: &str = "https://api.github.com/repos/unisequence/Solbreaker/releases";
const DOWNLOADS: &str = "https://github.com/unisequence/Solbreaker/releases/download/v";

fn release_api_url(version: &str) -> String {
    if version.contains('-') {
        format!("{RELEASES}/tags/v{version}")
    } else {
        format!("{RELEASES}/latest")
    }
}

/// Extract the `browser_download_url` for the Windows x64 GUI archive and SHA256SUMS.txt
/// from a GitHub Releases JSON response without external dependencies.
fn parse_release_assets(json: &str, version: &str) -> Option<(String, String, String)> {
    let mut archive = None;
    let mut sums = None;

    let needle = "\"browser_download_url\"";
    let mut cursor = json;
    while let Some(pos) = cursor.find(needle) {
        cursor = &cursor[pos + needle.len()..];
        let Some(colon) = cursor.find(':') else { break };
        cursor = cursor[colon + 1..].trim_start();
        if !cursor.starts_with('"') {
            continue;
        }
        cursor = &cursor[1..];
        let Some(end) = cursor.find('"') else { break };
        let url = &cursor[..end];
        cursor = &cursor[end + 1..];

        let Some((tag, file_name)) = url.strip_prefix(DOWNLOADS).and_then(|s| s.split_once('/'))
            else { continue };
        if tag.is_empty() || !tag.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'-')
            || (version.contains('-') && tag != version)
            || (!version.contains('-') && tag.contains('-')) {
            continue;
        }
        if file_name == format!("Solbreaker-{tag}-windows-x64.zip") {
            archive = Some((tag, url, file_name));
        } else if file_name == "SHA256SUMS" || file_name == "SHA256SUMS.txt" {
            sums = Some((tag, url));
        }
    }
    let (tag, url, name) = archive?;
    let (sums_tag, sums_url) = sums?;
    (tag == sums_tag).then(|| (url.to_string(), name.to_string(), sums_url.to_string()))
}

/// Extract expected lowercase SHA-256 hex digest for `target_file` from SHA256SUMS.txt.
fn parse_sha256_for(sums_text: &str, target_file: &str) -> Option<String> {
    for line in sums_text.lines() {
        let mut parts = line.split_whitespace();
        let Some(hash) = parts.next() else { continue };
        let Some(name) = parts.next() else { continue };
        let clean = name.trim_start_matches('*');
        if clean == target_file && hash.len() == 64 && hash.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Some(hash.to_ascii_lowercase());
        }
    }
    None
}

fn has_installed_gui(root: &Path) -> bool {
    root.join("runtime").join("python").join("pythonw.exe").is_file()
        && root.join("tools").join("launch_gui.pyw").is_file()
}

fn find_extracted_root(stage: &Path) -> Option<PathBuf> {
    if has_installed_gui(stage) {
        return Some(stage.to_path_buf());
    }
    let entries = std::fs::read_dir(stage).ok()?;
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_dir() && has_installed_gui(&path) {
            return Some(path);
        }
    }
    None
}

/// Own only a directory created by this installation. Drop also runs on
/// cancellation and on errors during download, validation or extraction.
struct InstallScratch(PathBuf);

impl InstallScratch {
    fn create(parent: &Path) -> std::io::Result<Self> {
        let pid = std::process::id();
        for n in 0..100 {
            let path = parent.join(format!(".solbreaker-install-{pid}-{n}"));
            match std::fs::create_dir(&path) {
                Ok(()) => return Ok(Self(path)),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(e),
            }
        }
        Err(std::io::ErrorKind::AlreadyExists.into())
    }
}

impl Drop for InstallScratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

#[cfg(windows)]
mod win {
    use super::*;
    use std::ffi::{OsStr, OsString};
    use std::fs::{self, File};
    use std::io::{Read, Write};
    use std::os::windows::ffi::{OsStrExt, OsStringExt};
    use std::os::windows::process::CommandExt;
    use std::process::Command;
    use std::ptr::{null, null_mut};
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::{Arc, Mutex};
    use std::thread;

    type Hwnd = *mut core::ffi::c_void;
    type Hinstance = *mut core::ffi::c_void;
    type Hinternet = *mut core::ffi::c_void;
    type Hfont = *mut core::ffi::c_void;
    type Handle = *mut core::ffi::c_void;

    const WS_OVERLAPPED: u32 = 0x0000_0000;
    const WS_CAPTION: u32 = 0x00C0_0000;
    const WS_SYSMENU: u32 = 0x0008_0000;
    const WS_MINIMIZEBOX: u32 = 0x0002_0000;
    const WS_VISIBLE: u32 = 0x1000_0000;
    const WS_CHILD: u32 = 0x4000_0000;
    const WS_BORDER: u32 = 0x0080_0000;
    const WS_TABSTOP: u32 = 0x0001_0000;
    const ES_AUTOHSCROLL: u32 = 0x0080;
    const BS_OWNERDRAW: u32 = 0x000B;
    const PBS_SMOOTH: u32 = 0x01;
    const PBS_MARQUEE: u32 = 0x08;
    const PBM_SETRANGE32: u32 = 0x0406;
    const PBM_SETPOS: u32 = 0x0402;
    const PBM_SETMARQUEE: u32 = 0x040A;
    const WM_DESTROY: u32 = 0x0002;
    const WM_CLOSE: u32 = 0x0010;
    const WM_SETFONT: u32 = 0x0030;
    const WM_DRAWITEM: u32 = 0x002B;
    const WM_COMMAND: u32 = 0x0111;
    const WM_CTLCOLOREDIT: u32 = 0x0133;
    const WM_CTLCOLORSTATIC: u32 = 0x0138;
    const WM_APP: u32 = 0x8000;
    const WM_UPDATE_UI: u32 = WM_APP + 1;
    const WM_INSTALL_DONE: u32 = WM_APP + 2;
    const ID_BROWSE: usize = 101;
    const ID_INSTALL: usize = 102;
    const ID_CANCEL: usize = 103;
    const BIF_RETURNONLYFSDIRS: u32 = 0x0001;
    const BIF_NEWDIALOGSTYLE: u32 = 0x0040;
    const SW_SHOW: i32 = 5;
    const TRANSPARENT: i32 = 1;
    const DT_CENTER: u32 = 0x01;
    const DT_VCENTER: u32 = 0x04;
    const DT_SINGLELINE: u32 = 0x20;
    const ODS_SELECTED: u32 = 0x0001;
    const COLOR_BG: u32 = 0x0018_0F10;        // #100f18
    const COLOR_SURFACE: u32 = 0x0026_1719;   // #191726
    const COLOR_BTN: u32 = 0x0030_1E21;       // #211e30
    const COLOR_BTN_PRESS: u32 = 0x003E_292E; // #2e293e
    const COLOR_BORDER: u32 = 0x0059_383F;    // #3f3859
    const COLOR_ACCENT: u32 = 0x00FF_C2D2;    // #d2c2ff
    const COLOR_ACCENT_PRESS: u32 = 0x00FF_D5E1; // #e1d5ff
    const COLOR_TEXT: u32 = 0x00F5_EAED;      // #edeaf5
    const COLOR_MUTED: u32 = 0x00C8_AFB5;     // #b5afc8
    const COLOR_DARK_TEXT: u32 = 0x0024_151B; // #1b1524
    const MB_OK: u32 = 0x0000_0000;
    const MB_ICONERROR: u32 = 0x0000_0010;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;

    const WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY: u32 = 4;
    const WINHTTP_FLAG_SECURE: u32 = 0x0080_0000;
    const WINHTTP_QUERY_STATUS_CODE: u32 = 19;
    const WINHTTP_QUERY_CONTENT_LENGTH: u32 = 5;
    const WINHTTP_QUERY_FLAG_NUMBER: u32 = 0x2000_0000;
    const WINHTTP_OPTION_REDIRECT_POLICY: u32 = 88;
    const WINHTTP_OPTION_REDIRECT_POLICY_ALWAYS: u32 = 2;

    #[repr(C)]
    struct WndClassW {
        style: u32,
        wnd_proc: unsafe extern "system" fn(Hwnd, u32, usize, isize) -> isize,
        cls_extra: i32,
        wnd_extra: i32,
        instance: Hinstance,
        icon: Handle,
        cursor: Handle,
        background: Handle,
        menu_name: *const u16,
        class_name: *const u16,
    }

    #[repr(C)]
    struct Point {
        x: i32,
        y: i32,
    }

    #[repr(C)]
    struct Msg {
        hwnd: Hwnd,
        message: u32,
        wparam: usize,
        lparam: isize,
        time: u32,
        pt: Point,
    }

    #[repr(C)]
    struct InitCommonControlsEx {
        size: u32,
        icc: u32,
    }

    #[repr(C)]
    struct UrlComponents {
        struct_size: u32,
        scheme: *mut u16,
        scheme_len: u32,
        scheme_id: i32,
        host_name: *mut u16,
        host_name_len: u32,
        port: u16,
        user_name: *mut u16,
        user_name_len: u32,
        password: *mut u16,
        password_len: u32,
        url_path: *mut u16,
        url_path_len: u32,
        extra_info: *mut u16,
        extra_info_len: u32,
    }

    #[repr(C)]
    struct BrowseInfoW {
        owner: Hwnd,
        pidl_root: *const core::ffi::c_void,
        display_name: *mut u16,
        title: *const u16,
        flags: u32,
        callback: *const core::ffi::c_void,
        lparam: isize,
        image: i32,
    }

    #[link(name = "shell32")]
    extern "system" {
        fn SHBrowseForFolderW(bi: *mut BrowseInfoW) -> *mut core::ffi::c_void;
        fn SHGetPathFromIDListW(pidl: *const core::ffi::c_void, path: *mut u16) -> i32;
    }

    #[link(name = "ole32")]
    extern "system" {
        fn CoInitializeEx(reserved: *mut core::ffi::c_void, coinit: u32) -> i32;
        fn CoTaskMemFree(ptr: *mut core::ffi::c_void);
    }

    #[link(name = "kernel32")]
    extern "system" {
        fn GetModuleHandleW(name: *const u16) -> Hinstance;
    }

    #[repr(C)]
    struct Rect {
        left: i32,
        top: i32,
        right: i32,
        bottom: i32,
    }

    #[repr(C)]
    struct DrawItemStruct {
        ctl_type: u32,
        ctl_id: u32,
        item_id: u32,
        item_action: u32,
        item_state: u32,
        hwnd_item: Hwnd,
        hdc: Handle,
        rc_item: Rect,
        item_data: usize,
    }

    #[link(name = "dwmapi")]
    extern "system" {
        fn DwmSetWindowAttribute(
            hwnd: Hwnd, attr: u32, val: *const core::ffi::c_void, size: u32,
        ) -> i32;
    }

    #[link(name = "gdi32")]
    extern "system" {
        fn CreateSolidBrush(color: u32) -> Handle;
        fn CreatePen(style: i32, width: i32, color: u32) -> Handle;
        fn SelectObject(hdc: Handle, obj: Handle) -> Handle;
        fn DeleteObject(obj: Handle) -> i32;
        fn RoundRect(hdc: Handle, l: i32, t: i32, r: i32, b: i32, w: i32, h: i32) -> i32;
        fn SetBkMode(hdc: Handle, mode: i32) -> i32;
        fn SetBkColor(hdc: Handle, color: u32) -> u32;
        fn SetTextColor(hdc: Handle, color: u32) -> u32;
        fn CreateFontW(
            height: i32, width: i32, esc: i32, orient: i32, weight: i32,
            italic: u32, underline: u32, strike: u32, charset: u32,
            out_prec: u32, clip_prec: u32, quality: u32, pitch: u32, face: *const u16,
        ) -> Hfont;
    }

    #[link(name = "comctl32")]
    extern "system" {
        fn InitCommonControlsEx(icc: *const InitCommonControlsEx) -> i32;
    }

    #[link(name = "user32")]
    extern "system" {
        fn RegisterClassW(wc: *const WndClassW) -> u16;
        fn CreateWindowExW(
            ex_style: u32, class_name: *const u16, window_name: *const u16, style: u32,
            x: i32, y: i32, w: i32, h: i32, parent: Hwnd, menu: Handle,
            instance: Hinstance, param: *mut core::ffi::c_void,
        ) -> Hwnd;
        fn DefWindowProcW(hwnd: Hwnd, msg: u32, wparam: usize, lparam: isize) -> isize;
        fn ShowWindow(hwnd: Hwnd, cmd: i32) -> i32;
        fn UpdateWindow(hwnd: Hwnd) -> i32;
        fn GetMessageW(msg: *mut Msg, hwnd: Hwnd, min: u32, max: u32) -> i32;
        fn TranslateMessage(msg: *const Msg) -> i32;
        fn DispatchMessageW(msg: *const Msg) -> isize;
        fn PostMessageW(hwnd: Hwnd, msg: u32, wparam: usize, lparam: isize) -> i32;
        fn PostQuitMessage(code: i32);
        fn DestroyWindow(hwnd: Hwnd) -> i32;
        fn SendMessageW(hwnd: Hwnd, msg: u32, wparam: usize, lparam: isize) -> isize;
        fn SetWindowTextW(hwnd: Hwnd, text: *const u16) -> i32;
        fn GetWindowTextW(hwnd: Hwnd, buf: *mut u16, max_count: i32) -> i32;
        fn DrawTextW(hdc: Handle, text: *const u16, count: i32, rect: *mut Rect, format: u32) -> i32;
        fn FillRect(hdc: Handle, rect: *const Rect, brush: Handle) -> i32;
        fn MessageBoxW(hwnd: Hwnd, text: *const u16, caption: *const u16, flags: u32) -> i32;
        fn GetSystemMetrics(index: i32) -> i32;
        fn LoadIconW(instance: Hinstance, name: *const u16) -> Handle;
        fn LoadCursorW(instance: Hinstance, name: *const u16) -> Handle;
    }

    #[link(name = "winhttp")]
    extern "system" {
        fn WinHttpOpen(
            agent: *const u16, access_type: u32, proxy: *const u16, bypass: *const u16, flags: u32,
        ) -> Hinternet;
        fn WinHttpCrackUrl(url: *const u16, len: u32, flags: u32, comp: *mut UrlComponents) -> i32;
        fn WinHttpConnect(session: Hinternet, server: *const u16, port: u16, reserved: u32) -> Hinternet;
        fn WinHttpOpenRequest(
            connect: Hinternet, verb: *const u16, object: *const u16, version: *const u16,
            referrer: *const u16, accept: *const *const u16, flags: u32,
        ) -> Hinternet;
        fn WinHttpSetOption(handle: Hinternet, option: u32, buf: *const core::ffi::c_void, len: u32) -> i32;
        fn WinHttpSendRequest(
            req: Hinternet, headers: *const u16, headers_len: u32,
            optional: *const core::ffi::c_void, optional_len: u32, total_len: u32, ctx: usize,
        ) -> i32;
        fn WinHttpReceiveResponse(req: Hinternet, reserved: *mut core::ffi::c_void) -> i32;
        fn WinHttpQueryHeaders(
            req: Hinternet, info_level: u32, name: *const u16,
            buf: *mut core::ffi::c_void, buf_len: *mut u32, index: *mut u32,
        ) -> i32;
        fn WinHttpReadData(
            req: Hinternet, buf: *mut core::ffi::c_void, to_read: u32, read: *mut u32,
        ) -> i32;
        fn WinHttpCloseHandle(handle: Hinternet) -> i32;
    }

    #[link(name = "bcrypt")]
    extern "system" {
        fn BCryptOpenAlgorithmProvider(
            alg: *mut Handle, alg_id: *const u16, impl_name: *const u16, flags: u32,
        ) -> i32;
        fn BCryptCloseAlgorithmProvider(alg: Handle, flags: u32) -> i32;
        fn BCryptCreateHash(
            alg: Handle, hash: *mut Handle, obj: *mut u8, obj_len: u32,
            secret: *const u8, secret_len: u32, flags: u32,
        ) -> i32;
        fn BCryptHashData(hash: Handle, input: *const u8, input_len: u32, flags: u32) -> i32;
        fn BCryptFinishHash(hash: Handle, output: *mut u8, output_len: u32, flags: u32) -> i32;
        fn BCryptDestroyHash(hash: Handle) -> i32;
    }

    fn wide(s: &str) -> Vec<u16> {
        OsStr::new(s).encode_wide().chain(Some(0)).collect()
    }

    fn show_error(msg: &str) {
        let text = wide(msg);
        let title = wide("Solbreaker");
        unsafe {
            MessageBoxW(null_mut(), text.as_ptr(), title.as_ptr(), MB_OK | MB_ICONERROR);
        }
    }

    fn launch_gui(root: &Path) -> Result<(), String> {
        let pythonw = root.join("runtime").join("python").join("pythonw.exe");
        let script = root.join("tools").join("launch_gui.pyw");
        let extra: Vec<std::ffi::OsString> = std::env::args_os().skip(1).collect();
        loop {
            let mut cmd = Command::new(&pythonw);
            cmd.arg(&script);
            if extra.is_empty() {
                cmd.arg(root.join("runtime").join("manager.json"));
            } else {
                cmd.args(&extra);
            }
            let status = cmd
                .env("SOLBREAKER_RELEASE_LAUNCHER", "1")
                .env("PYTHONUTF8", "1")
                .env("PYTHONIOENCODING", "utf-8")
                .current_dir(root)
                .status()
                .map_err(|e| format!("Не удалось запустить Solbreaker: {e}"))?;
            if status.code() != Some(42) {
                return Ok(());
            }
            let stage = root.join(".solbreaker-update");
            let update_python = stage.join("payload").join("runtime").join("python").join("python.exe");
            let update_script = stage.join("apply.py");
            let log_path = root.join("runtime").join("launcher-update.log");
            let mut upd = Command::new(&update_python);
            upd.arg("-B")
                .arg(&update_script)
                .env("PYTHONUTF8", "1")
                .env("PYTHONIOENCODING", "utf-8")
                .current_dir(root)
                .creation_flags(CREATE_NO_WINDOW);
            if let Ok(log_file) = File::create(&log_path) {
                if let Ok(err_file) = log_file.try_clone() {
                    upd.stdout(log_file).stderr(err_file);
                }
            }
            let upd_status = upd
                .status()
                .map_err(|e| format!("Не удалось применить обновление Solbreaker: {e}"))?;
            if !upd_status.success() {
                return Err(format!(
                    "Обновление не завершилось. Подробности в {}.",
                    log_path.display()
                ));
            }
        }
    }

    struct HttpGuard(Hinternet);
    impl Drop for HttpGuard {
        fn drop(&mut self) {
            if !self.0.is_null() {
                unsafe { WinHttpCloseHandle(self.0); }
            }
        }
    }

    fn http_get<F>(url: &str, mut on_chunk: F) -> Result<(), String>
    where
        F: FnMut(&[u8], u64, u64) -> Result<(), String>,
    {
        let agent = wide("Solbreaker-Launcher/0.7");
        let session = HttpGuard(unsafe {
            WinHttpOpen(agent.as_ptr(), WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY, null(), null(), 0)
        });
        if session.0.is_null() {
            return Err("Не удалось инициализировать WinHTTP.".into());
        }

        let url_w = wide(url);
        let mut host_buf = vec![0u16; 256];
        let mut path_buf = vec![0u16; 2048];
        let mut extra_buf = vec![0u16; 2048];
        let mut comp = UrlComponents {
            struct_size: core::mem::size_of::<UrlComponents>() as u32,
            scheme: null_mut(), scheme_len: 0, scheme_id: 0,
            host_name: host_buf.as_mut_ptr(), host_name_len: host_buf.len() as u32,
            port: 0,
            user_name: null_mut(), user_name_len: 0,
            password: null_mut(), password_len: 0,
            url_path: path_buf.as_mut_ptr(), url_path_len: path_buf.len() as u32,
            extra_info: extra_buf.as_mut_ptr(), extra_info_len: extra_buf.len() as u32,
        };
        if unsafe { WinHttpCrackUrl(url_w.as_ptr(), 0, 0, &mut comp) } == 0 {
            return Err(format!("Некорректный адрес загрузки: {url}"));
        }
        let host = String::from_utf16_lossy(&host_buf[..comp.host_name_len as usize]);
        let mut object = String::from_utf16_lossy(&path_buf[..comp.url_path_len as usize]);
        if comp.extra_info_len > 0 {
            object.push_str(&String::from_utf16_lossy(&extra_buf[..comp.extra_info_len as usize]));
        }
        let host_w = wide(&host);
        let obj_w = wide(&object);
        let verb_w = wide("GET");

        let connect = HttpGuard(unsafe { WinHttpConnect(session.0, host_w.as_ptr(), comp.port, 0) });
        if connect.0.is_null() {
            return Err(format!("Не удалось подключиться к {host}."));
        }
        let flags = if comp.scheme_id == 2 { WINHTTP_FLAG_SECURE } else { 0 };
        let req = HttpGuard(unsafe {
            WinHttpOpenRequest(connect.0, verb_w.as_ptr(), obj_w.as_ptr(), null(), null(), null(), flags)
        });
        if req.0.is_null() {
            return Err("Не удалось создать HTTP-запрос.".into());
        }
        let redirect = WINHTTP_OPTION_REDIRECT_POLICY_ALWAYS;
        unsafe {
            WinHttpSetOption(
                req.0, WINHTTP_OPTION_REDIRECT_POLICY,
                &redirect as *const u32 as *const core::ffi::c_void, 4,
            );
        }
        let hdr = wide("Accept: application/vnd.github+json\r\n");
        if unsafe { WinHttpSendRequest(req.0, hdr.as_ptr(), u32::MAX, null(), 0, 0, 0) } == 0
            || unsafe { WinHttpReceiveResponse(req.0, null_mut()) } == 0
        {
            return Err("Нет ответа от GitHub. Проверь интернет-соединение.".into());
        }

        let mut status: u32 = 0;
        let mut status_len: u32 = 4;
        unsafe {
            WinHttpQueryHeaders(
                req.0, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                null(), &mut status as *mut u32 as *mut core::ffi::c_void, &mut status_len, null_mut(),
            );
        }
        if status < 200 || status >= 300 {
            return Err(format!("GitHub вернул ошибку HTTP {status}."));
        }

        let mut len_buf = vec![0u16; 64];
        let mut len_bytes = (len_buf.len() * 2) as u32;
        let total: u64 = if unsafe {
            WinHttpQueryHeaders(
                req.0, WINHTTP_QUERY_CONTENT_LENGTH, null(),
                len_buf.as_mut_ptr() as *mut core::ffi::c_void, &mut len_bytes, null_mut(),
            )
        } != 0 {
            String::from_utf16_lossy(&len_buf[..(len_bytes as usize / 2)])
                .trim().parse().unwrap_or(0)
        } else {
            0
        };

        let mut buf = vec![0u8; 65536];
        let mut received: u64 = 0;
        loop {
            let mut n: u32 = 0;
            if unsafe { WinHttpReadData(req.0, buf.as_mut_ptr() as *mut core::ffi::c_void, buf.len() as u32, &mut n) } == 0 {
                return Err("Ошибка чтения данных при скачивании.".into());
            }
            if n == 0 {
                break;
            }
            received += n as u64;
            on_chunk(&buf[..n as usize], received, total)?;
        }
        Ok(())
    }

    fn http_get_text(url: &str) -> Result<String, String> {
        let mut data = Vec::new();
        http_get(url, |chunk, recv, _| {
            if recv > 4 << 20 {
                return Err("Слишком большой ответ сервера обновлений.".into());
            }
            data.extend_from_slice(chunk);
            Ok(())
        })?;
        String::from_utf8(data).map_err(|_| "Некорректная кодировка ответа сервера.".into())
    }

    fn sha256_file(path: &Path) -> Result<String, String> {
        let alg_name = wide("SHA256");
        let mut alg: Handle = null_mut();
        if unsafe { BCryptOpenAlgorithmProvider(&mut alg, alg_name.as_ptr(), null(), 0) } != 0 {
            return Err("Не удалось инициализировать проверку SHA-256.".into());
        }
        let mut hash: Handle = null_mut();
        let rc = unsafe { BCryptCreateHash(alg, &mut hash, null_mut(), 0, null(), 0, 0) };
        if rc != 0 {
            unsafe { BCryptCloseAlgorithmProvider(alg, 0); }
            return Err("Не удалось создать хеш SHA-256.".into());
        }

        let mut file = File::open(path).map_err(|e| format!("Не удалось открыть архив: {e}"))?;
        let mut buf = vec![0u8; 65536];
        loop {
            let n = file.read(&mut buf).map_err(|e| format!("Ошибка чтения архива: {e}"))?;
            if n == 0 {
                break;
            }
            if unsafe { BCryptHashData(hash, buf.as_ptr(), n as u32, 0) } != 0 {
                unsafe {
                    BCryptDestroyHash(hash);
                    BCryptCloseAlgorithmProvider(alg, 0);
                }
                return Err("Ошибка вычисления SHA-256.".into());
            }
        }
        let mut digest = [0u8; 32];
        let fin = unsafe { BCryptFinishHash(hash, digest.as_mut_ptr(), 32, 0) };
        unsafe {
            BCryptDestroyHash(hash);
            BCryptCloseAlgorithmProvider(alg, 0);
        }
        if fin != 0 {
            return Err("Ошибка завершения проверки SHA-256.".into());
        }
        let mut hex = String::with_capacity(64);
        for b in digest {
            hex.push_str(&format!("{b:02x}"));
        }
        Ok(hex)
    }

    fn copy_dir_overwrite(src: &Path, dst: &Path) -> Result<(), String> {
        fs::create_dir_all(dst).map_err(|e| format!("Не удалось создать папку {}: {e}", dst.display()))?;
        for entry in fs::read_dir(src).map_err(|e| format!("Ошибка чтения {}: {e}", src.display()))? {
            let entry = entry.map_err(|e| format!("Ошибка чтения файла: {e}"))?;
            let from = entry.path();
            let to = dst.join(entry.file_name());
            if from.is_dir() {
                copy_dir_overwrite(&from, &to)?;
            } else {
                if to.exists() {
                    let _ = fs::remove_file(&to);
                }
                if fs::rename(&from, &to).is_err() {
                    fs::copy(&from, &to)
                        .map_err(|e| format!("Не удалось скопировать {}: {e}", to.display()))?;
                }
            }
        }
        Ok(())
    }

    fn create_desktop_shortcut(exe_path: &Path, work_dir: &Path) {
        let esc = |p: &Path| p.to_string_lossy().replace('\'', "''");
        let script = format!(
            "$d=[Environment]::GetFolderPath('Desktop');if($d){{\
             $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'Solbreaker.lnk'));\
             $s.TargetPath='{}';$s.WorkingDirectory='{}';$s.IconLocation='{},0';$s.Save()}}",
            esc(exe_path), esc(work_dir), esc(exe_path)
        );
        let _ = Command::new("powershell.exe")
            .args(["-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", &script])
            .creation_flags(CREATE_NO_WINDOW)
            .status();
    }

    struct UiState {
        status: String,
        percent: i32, // -1 = marquee
        error: Option<String>,
    }

    static UI_STATE: Mutex<Option<Arc<Mutex<UiState>>>> = Mutex::new(None);
    static LABEL_HWND: Mutex<usize> = Mutex::new(0);
    static TITLE_HWND: Mutex<usize> = Mutex::new(0);
    static BAR_HWND: Mutex<usize> = Mutex::new(0);
    static LAST_MARQUEE: Mutex<bool> = Mutex::new(false);
    static CANCELLED: AtomicBool = AtomicBool::new(false);
    static BG_BRUSH: Mutex<usize> = Mutex::new(0);
    static SURFACE_BRUSH: Mutex<usize> = Mutex::new(0);

    fn enable_dark_titlebar(hwnd: Hwnd) {
        let on: u32 = 1;
        unsafe {
            let _ = DwmSetWindowAttribute(hwnd, 20, &on as *const u32 as *const core::ffi::c_void, 4);
        }
    }

    fn make_font(height: i32, weight: i32) -> Hfont {
        let face = wide("Segoe UI");
        unsafe { CreateFontW(height, 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 5, 0, face.as_ptr()) }
    }

    fn get_bg_brush() -> Handle {
        let mut g = BG_BRUSH.lock().unwrap();
        if *g == 0 {
            *g = unsafe { CreateSolidBrush(COLOR_BG) } as usize;
        }
        *g as Handle
    }

    fn get_surface_brush() -> Handle {
        let mut g = SURFACE_BRUSH.lock().unwrap();
        if *g == 0 {
            *g = unsafe { CreateSolidBrush(COLOR_SURFACE) } as usize;
        }
        *g as Handle
    }

    unsafe fn draw_themed_button(dis: &DrawItemStruct) {
        let pressed = (dis.item_state & ODS_SELECTED) != 0;
        let is_primary = dis.ctl_id as usize == ID_INSTALL;
        let fill_color = if is_primary {
            if pressed { COLOR_ACCENT_PRESS } else { COLOR_ACCENT }
        } else if pressed {
            COLOR_BTN_PRESS
        } else {
            COLOR_BTN
        };
        let border_color = if is_primary { fill_color } else { COLOR_BORDER };
        let text_color = if is_primary { COLOR_DARK_TEXT } else { COLOR_TEXT };

        FillRect(dis.hdc, &dis.rc_item, get_bg_brush());
        let brush = CreateSolidBrush(fill_color);
        let pen = CreatePen(0, 1, border_color);
        let old_b = SelectObject(dis.hdc, brush);
        let old_p = SelectObject(dis.hdc, pen);
        RoundRect(
            dis.hdc,
            dis.rc_item.left,
            dis.rc_item.top,
            dis.rc_item.right,
            dis.rc_item.bottom,
            10,
            10,
        );
        SelectObject(dis.hdc, old_b);
        SelectObject(dis.hdc, old_p);
        DeleteObject(brush);
        DeleteObject(pen);

        let mut buf = [0u16; 128];
        let n = GetWindowTextW(dis.hwnd_item, buf.as_mut_ptr(), buf.len() as i32);
        if n > 0 {
            let mut rc = Rect {
                left: dis.rc_item.left,
                top: dis.rc_item.top,
                right: dis.rc_item.right,
                bottom: dis.rc_item.bottom,
            };
            SetBkMode(dis.hdc, TRANSPARENT);
            SetTextColor(dis.hdc, text_color);
            DrawTextW(dis.hdc, buf.as_ptr(), n, &mut rc, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
        }
    }

    unsafe extern "system" fn wnd_proc(hwnd: Hwnd, msg: u32, wparam: usize, lparam: isize) -> isize {
        match msg {
            WM_CTLCOLORSTATIC => {
                let hdc = wparam as Handle;
                let ctl = lparam as Hwnd;
                let is_title = ctl as usize == *TITLE_HWND.lock().unwrap();
                SetTextColor(hdc, if is_title { 0x00FF_FFFF } else { COLOR_MUTED });
                SetBkMode(hdc, TRANSPARENT);
                get_bg_brush() as isize
            }
            WM_UPDATE_UI => {
                if let Some(arc) = UI_STATE.lock().ok().and_then(|g| g.clone()) {
                    if let Ok(st) = arc.lock() {
                        let lbl = *LABEL_HWND.lock().unwrap() as Hwnd;
                        let bar = *BAR_HWND.lock().unwrap() as Hwnd;
                        let w = wide(&st.status);
                        SetWindowTextW(lbl, w.as_ptr());
                        let mut was_marquee = LAST_MARQUEE.lock().unwrap();
                        if st.percent < 0 {
                            if !*was_marquee {
                                SendMessageW(bar, PBM_SETMARQUEE, 1, 30);
                                *was_marquee = true;
                            }
                        } else {
                            if *was_marquee {
                                SendMessageW(bar, PBM_SETMARQUEE, 0, 0);
                                *was_marquee = false;
                            }
                            SendMessageW(bar, PBM_SETPOS, st.percent as usize, 0);
                        }
                    }
                }
                0
            }
            WM_INSTALL_DONE => {
                DestroyWindow(hwnd);
                0
            }
            WM_CLOSE => {
                CANCELLED.store(true, Ordering::SeqCst);
                DestroyWindow(hwnd);
                0
            }
            WM_DESTROY => {
                PostQuitMessage(0);
                0
            }
            _ => DefWindowProcW(hwnd, msg, wparam, lparam),
        }
    }

    fn run_bootstrap_install(install_dir: PathBuf) -> Result<(), String> {
        let icc = InitCommonControlsEx { size: 8, icc: 0x0000_0020 }; // ICC_PROGRESS_CLASS
        unsafe { InitCommonControlsEx(&icc); }

        let hinst = unsafe { GetModuleHandleW(null()) };
        let class_name = wide("SolbreakerInstallerWnd");
        let wc = WndClassW {
            style: 0,
            wnd_proc,
            cls_extra: 0,
            wnd_extra: 0,
            instance: hinst,
            icon: unsafe { LoadIconW(hinst, 1 as *const u16) },
            cursor: unsafe { LoadCursorW(null_mut(), 32512 as *const u16) },
            background: get_bg_brush(),
            menu_name: null(),
            class_name: class_name.as_ptr(),
        };
        unsafe { RegisterClassW(&wc); }

        let w = 520;
        let h = 195;
        let x = (unsafe { GetSystemMetrics(0) } - w) / 2;
        let y = (unsafe { GetSystemMetrics(1) } - h) / 2;
        let title = wide("Solbreaker");
        let hwnd = unsafe {
            CreateWindowExW(
                0, class_name.as_ptr(), title.as_ptr(),
                WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_VISIBLE,
                x, y, w, h, null_mut(), null_mut(), hinst, null_mut(),
            )
        };
        if hwnd.is_null() {
            return Err("Не удалось создать окно установщика.".into());
        }
        enable_dark_titlebar(hwnd);

        let title_font = make_font(-22, 700);
        let body_font = make_font(-14, 400);
        let static_cls = wide("STATIC");
        let head_text = wide("Устанавливаем Solbreaker");
        let init_text = wide("Ищем сборку Solbreaker на GitHub…");
        let head_lbl = unsafe {
            CreateWindowExW(
                0, static_cls.as_ptr(), head_text.as_ptr(),
                WS_CHILD | WS_VISIBLE, 28, 22, 460, 32, hwnd, null_mut(), hinst, null_mut(),
            )
        };
        let lbl = unsafe {
            CreateWindowExW(
                0, static_cls.as_ptr(), init_text.as_ptr(),
                WS_CHILD | WS_VISIBLE, 28, 60, 460, 28, hwnd, null_mut(), hinst, null_mut(),
            )
        };
        let bar_cls = wide("msctls_progress32");
        let bar = unsafe {
            CreateWindowExW(
                0, bar_cls.as_ptr(), null(),
                WS_CHILD | WS_VISIBLE | PBS_SMOOTH | PBS_MARQUEE,
                28, 104, 456, 16, hwnd, null_mut(), hinst, null_mut(),
            )
        };
        unsafe {
            SendMessageW(head_lbl, WM_SETFONT, title_font as usize, 1);
            SendMessageW(lbl, WM_SETFONT, body_font as usize, 1);
            SendMessageW(bar, PBM_SETRANGE32, 0, 1000);
            SendMessageW(bar, PBM_SETMARQUEE, 1, 30);
            *TITLE_HWND.lock().unwrap() = head_lbl as usize;
            ShowWindow(hwnd, SW_SHOW);
            UpdateWindow(hwnd);
        }

        let state = Arc::new(Mutex::new(UiState {
            status: "Ищем сборку Solbreaker на GitHub…".into(),
            percent: -1,
            error: None,
        }));
        *UI_STATE.lock().unwrap() = Some(state.clone());
        *LABEL_HWND.lock().unwrap() = lbl as usize;
        *BAR_HWND.lock().unwrap() = bar as usize;
        *LAST_MARQUEE.lock().unwrap() = true;

        let hwnd_raw = hwnd as usize;
        let state_bg = state.clone();
        let target_bg = install_dir.clone();
        thread::spawn(move || {
            let set_ui = |text: &str, pct: i32| {
                if let Ok(mut s) = state_bg.lock() {
                    s.status = text.to_string();
                    s.percent = pct;
                }
                unsafe { PostMessageW(hwnd_raw as Hwnd, WM_UPDATE_UI, 0, 0); }
            };

            let res: Result<(), String> = (|| {
                if CANCELLED.load(Ordering::SeqCst) {
                    return Err("Установка отменена.".into());
                }
                let version = env!("CARGO_PKG_VERSION");
                let json = http_get_text(&release_api_url(version)).map_err(|e| {
                    format!(
                        "{e}\n\nЕсли GitHub временно недоступен, скачай архив Solbreaker-*-windows-x64.zip вручную со страницы релизов."
                    )
                })?;
                let (zip_url, zip_name, sums_url) = parse_release_assets(&json, version)
                    .ok_or_else(|| "В релизе нет архива для Windows или контрольных сумм.".to_string())?;
                set_ui("Загружаем контрольные суммы…", -1);
                let expected_hash = parse_sha256_for(&http_get_text(&sums_url)?, &zip_name)
                    .ok_or_else(|| "Не найдена контрольная сумма архива.".to_string())?;

                fs::create_dir_all(&target_bg)
                    .map_err(|e| format!("Не удалось создать папку {}: {e}", target_bg.display()))?;
                let scratch = InstallScratch::create(&target_bg)
                    .map_err(|e| format!("Не удалось создать временную папку: {e}"))?;
                let zip_path = scratch.0.join("download.zip");
                let mut out = File::create(&zip_path)
                    .map_err(|e| format!("Не удалось создать файл загрузки: {e}"))?;

                let mut last_pct: i32 = -2;
                http_get(&zip_url, |chunk, recv, total| {
                    if recv > 512 << 20 || total > 512 << 20 {
                        return Err("Архив превышает допустимый размер.".into());
                    }
                    if CANCELLED.load(Ordering::SeqCst) {
                        return Err("Установка отменена.".into());
                    }
                    out.write_all(chunk).map_err(|e| format!("Ошибка записи на диск: {e}"))?;
                    if total > 0 {
                        let pct = ((recv * 1000) / total).min(1000) as i32;
                        if pct != last_pct && (pct - last_pct >= 5 || pct == 1000) {
                            last_pct = pct;
                            let mb_r = recv as f64 / (1024.0 * 1024.0);
                            let mb_t = total as f64 / (1024.0 * 1024.0);
                            set_ui(&format!("Скачиваем Solbreaker… {}% ({:.0} / {:.0} МБ)", pct / 10, mb_r, mb_t), pct);
                        }
                    } else if last_pct == -2 {
                        last_pct = -1;
                        set_ui("Скачиваем Solbreaker…", -1);
                    }
                    Ok(())
                })?;
                drop(out);

                set_ui("Проверяем целостность файлов…", -1);
                if sha256_file(&zip_path)? != expected_hash {
                    return Err("Файлы архива повреждены. Попробуй запустить ещё раз.".into());
                }

                set_ui("Распаковываем Solbreaker…", -1);
                let stage = scratch.0.join("payload");
                fs::create_dir(&stage)
                    .map_err(|e| format!("Не удалось создать временную папку: {e}"))?;
                let status = Command::new("tar.exe")
                    .arg("-xf").arg(&zip_path)
                    .arg("-C").arg(&stage)
                    .creation_flags(CREATE_NO_WINDOW)
                    .status()
                    .map_err(|e| format!("Не удалось запустить распаковку (tar.exe): {e}"))?;
                let _ = fs::remove_file(&zip_path);
                if !status.success() {
                    return Err("Не удалось распаковать архив Solbreaker.".into());
                }

                let extracted = find_extracted_root(&stage)
                    .ok_or_else(|| "В архиве не найдены файлы Solbreaker.".to_string())?;
                copy_dir_overwrite(&extracted, &target_bg)?;

                let installed_exe = target_bg.join("Solbreaker.exe");
                if !installed_exe.is_file() {
                    if let Ok(self_exe) = std::env::current_exe() {
                        let _ = fs::copy(&self_exe, &installed_exe);
                    }
                }
                if installed_exe.is_file() {
                    create_desktop_shortcut(&installed_exe, &target_bg);
                }
                set_ui("Готово! Запускаем Solbreaker…", 1000);
                Ok(())
            })();

            if let Err(err) = res {
                if let Ok(mut s) = state_bg.lock() {
                    s.error = Some(err);
                }
            }
            unsafe { PostMessageW(hwnd_raw as Hwnd, WM_INSTALL_DONE, 0, 0); }
        });

        let mut msg = Msg {
            hwnd: null_mut(), message: 0, wparam: 0, lparam: 0, time: 0, pt: Point { x: 0, y: 0 },
        };
        unsafe {
            while GetMessageW(&mut msg, null_mut(), 0, 0) > 0 {
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        }

        if let Some(err) = state.lock().unwrap().error.take() {
            return Err(err);
        }
        Ok(())
    }

    static PICKER_EDIT_HWND: Mutex<usize> = Mutex::new(0);
    static PICKER_RESULT: Mutex<Option<PathBuf>> = Mutex::new(None);

    fn browse_folder(owner: Hwnd) -> Option<PathBuf> {
        let title = wide("Выбери папку для установки Solbreaker");
        let mut display = [0u16; 260];
        let mut bi = BrowseInfoW {
            owner,
            pidl_root: null(),
            display_name: display.as_mut_ptr(),
            title: title.as_ptr(),
            flags: BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE,
            callback: null(),
            lparam: 0,
            image: 0,
        };
        unsafe {
            CoInitializeEx(null_mut(), 0x2); // COINIT_APARTMENTTHREADED
            let pidl = SHBrowseForFolderW(&mut bi);
            if pidl.is_null() {
                return None;
            }
            let mut path_buf = [0u16; 1024];
            let ok = SHGetPathFromIDListW(pidl, path_buf.as_mut_ptr());
            CoTaskMemFree(pidl);
            if ok == 0 {
                return None;
            }
            let len = path_buf.iter().position(|&c| c == 0).unwrap_or(path_buf.len());
            let chosen = PathBuf::from(OsString::from_wide(&path_buf[..len]));
            let is_named = chosen
                .file_name()
                .map(|n| n.to_string_lossy().eq_ignore_ascii_case("Solbreaker"))
                .unwrap_or(false);
            Some(if is_named { chosen } else { chosen.join("Solbreaker") })
        }
    }

    unsafe extern "system" fn picker_wnd_proc(hwnd: Hwnd, msg: u32, wparam: usize, lparam: isize) -> isize {
        match msg {
            WM_CTLCOLORSTATIC => {
                let hdc = wparam as Handle;
                let ctl = lparam as Hwnd;
                let is_title = ctl as usize == *TITLE_HWND.lock().unwrap();
                SetTextColor(hdc, if is_title { 0x00FF_FFFF } else { COLOR_MUTED });
                SetBkMode(hdc, TRANSPARENT);
                get_bg_brush() as isize
            }
            WM_CTLCOLOREDIT => {
                let hdc = wparam as Handle;
                SetTextColor(hdc, COLOR_TEXT);
                SetBkColor(hdc, COLOR_SURFACE);
                get_surface_brush() as isize
            }
            WM_DRAWITEM => {
                let dis = &*(lparam as *const DrawItemStruct);
                draw_themed_button(dis);
                1
            }
            WM_COMMAND => {
                let id = wparam & 0xFFFF;
                if id == ID_BROWSE {
                    if let Some(dir) = browse_folder(hwnd) {
                        let edit = *PICKER_EDIT_HWND.lock().unwrap() as Hwnd;
                        let w = wide(&dir.to_string_lossy());
                        SetWindowTextW(edit, w.as_ptr());
                    }
                    return 0;
                }
                if id == ID_INSTALL {
                    let edit = *PICKER_EDIT_HWND.lock().unwrap() as Hwnd;
                    let mut buf = [0u16; 1024];
                    let n = GetWindowTextW(edit, buf.as_mut_ptr(), buf.len() as i32);
                    if n > 0 {
                        let raw = OsString::from_wide(&buf[..n as usize]).to_string_lossy().trim().to_string();
                        if !raw.is_empty() {
                            *PICKER_RESULT.lock().unwrap() = Some(PathBuf::from(raw));
                            DestroyWindow(hwnd);
                        }
                    }
                    return 0;
                }
                if id == ID_CANCEL {
                    *PICKER_RESULT.lock().unwrap() = None;
                    DestroyWindow(hwnd);
                    return 0;
                }
                0
            }
            WM_CLOSE => {
                *PICKER_RESULT.lock().unwrap() = None;
                DestroyWindow(hwnd);
                0
            }
            WM_DESTROY => {
                PostQuitMessage(0);
                0
            }
            _ => DefWindowProcW(hwnd, msg, wparam, lparam),
        }
    }

    fn choose_install_dir(default_dir: &Path) -> Option<PathBuf> {
        *PICKER_RESULT.lock().unwrap() = None;
        let hinst = unsafe { GetModuleHandleW(null()) };
        let class_name = wide("SolbreakerInstallPickerWnd");
        let wc = WndClassW {
            style: 0,
            wnd_proc: picker_wnd_proc,
            cls_extra: 0,
            wnd_extra: 0,
            instance: hinst,
            icon: unsafe { LoadIconW(hinst, 1 as *const u16) },
            cursor: unsafe { LoadCursorW(null_mut(), 32512 as *const u16) },
            background: get_bg_brush(),
            menu_name: null(),
            class_name: class_name.as_ptr(),
        };
        unsafe { RegisterClassW(&wc); }

        let w = 560;
        let h = 250;
        let x = (unsafe { GetSystemMetrics(0) } - w) / 2;
        let y = (unsafe { GetSystemMetrics(1) } - h) / 2;
        let title = wide("Solbreaker");
        let hwnd = unsafe {
            CreateWindowExW(
                0, class_name.as_ptr(), title.as_ptr(),
                WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_VISIBLE,
                x, y, w, h, null_mut(), null_mut(), hinst, null_mut(),
            )
        };
        if hwnd.is_null() {
            return Some(default_dir.to_path_buf());
        }
        enable_dark_titlebar(hwnd);

        let title_font = make_font(-24, 700);
        let body_font = make_font(-14, 400);
        let btn_font = make_font(-14, 600);
        let static_cls = wide("STATIC");
        let edit_cls = wide("EDIT");
        let btn_cls = wide("BUTTON");
        let heading = wide("Установка Solbreaker");
        let prompt = wide("Выбери папку для лаунчера и игры (понадобится ~25 ГБ свободного места):");
        let def_str = wide(&default_dir.to_string_lossy());
        let browse_txt = wide("Изменить…");
        let install_txt = wide("Установить Solbreaker");
        let cancel_txt = wide("Отмена");

        unsafe {
            let head_lbl = CreateWindowExW(
                0, static_cls.as_ptr(), heading.as_ptr(),
                WS_CHILD | WS_VISIBLE, 28, 22, 490, 34, hwnd, null_mut(), hinst, null_mut(),
            );
            let lbl = CreateWindowExW(
                0, static_cls.as_ptr(), prompt.as_ptr(),
                WS_CHILD | WS_VISIBLE, 28, 60, 496, 24, hwnd, null_mut(), hinst, null_mut(),
            );
            let edit = CreateWindowExW(
                0, edit_cls.as_ptr(), def_str.as_ptr(),
                WS_CHILD | WS_VISIBLE | WS_BORDER | WS_TABSTOP | ES_AUTOHSCROLL,
                28, 96, 380, 32, hwnd, null_mut(), hinst, null_mut(),
            );
            let btn_browse = CreateWindowExW(
                0, btn_cls.as_ptr(), browse_txt.as_ptr(),
                WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_OWNERDRAW,
                418, 96, 108, 32, hwnd, ID_BROWSE as Handle, hinst, null_mut(),
            );
            let btn_install = CreateWindowExW(
                0, btn_cls.as_ptr(), install_txt.as_ptr(),
                WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_OWNERDRAW,
                28, 152, 220, 40, hwnd, ID_INSTALL as Handle, hinst, null_mut(),
            );
            let btn_cancel = CreateWindowExW(
                0, btn_cls.as_ptr(), cancel_txt.as_ptr(),
                WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_OWNERDRAW,
                260, 152, 106, 40, hwnd, ID_CANCEL as Handle, hinst, null_mut(),
            );
            SendMessageW(head_lbl, WM_SETFONT, title_font as usize, 1);
            SendMessageW(lbl, WM_SETFONT, body_font as usize, 1);
            SendMessageW(edit, WM_SETFONT, body_font as usize, 1);
            SendMessageW(btn_browse, WM_SETFONT, btn_font as usize, 1);
            SendMessageW(btn_install, WM_SETFONT, btn_font as usize, 1);
            SendMessageW(btn_cancel, WM_SETFONT, btn_font as usize, 1);
            *TITLE_HWND.lock().unwrap() = head_lbl as usize;
            *PICKER_EDIT_HWND.lock().unwrap() = edit as usize;
            ShowWindow(hwnd, SW_SHOW);
            UpdateWindow(hwnd);
        }

        let mut msg = Msg {
            hwnd: null_mut(), message: 0, wparam: 0, lparam: 0, time: 0, pt: Point { x: 0, y: 0 },
        };
        unsafe {
            while GetMessageW(&mut msg, null_mut(), 0, 0) > 0 {
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        }
        PICKER_RESULT.lock().unwrap().take()
    }

    pub fn entry() {
        let exe = match std::env::current_exe() {
            Ok(p) => p,
            Err(e) => {
                show_error(&format!("Не удалось определить путь запуска: {e}"));
                return;
            }
        };
        let exe_dir = exe.parent().unwrap_or_else(|| Path::new("."));

        // 1. Portable mode: already inside an extracted Solbreaker directory
        if has_installed_gui(exe_dir) {
            if let Err(e) = launch_gui(exe_dir) {
                show_error(&e);
            }
            return;
        }

        // 2. Installed mode: check saved custom install_dir.txt or %LOCALAPPDATA%\Solbreaker
        let default_dir = match std::env::var_os("LOCALAPPDATA") {
            Some(base) => PathBuf::from(base).join("Solbreaker"),
            None => exe_dir.join("Solbreaker"),
        };
        let pointer_file = default_dir.join("install_dir.txt");
        if let Ok(saved) = fs::read_to_string(&pointer_file) {
            let custom = PathBuf::from(saved.trim());
            if !saved.trim().is_empty() && has_installed_gui(&custom) {
                if let Err(e) = launch_gui(&custom) {
                    show_error(&e);
                }
                return;
            }
        }
        if has_installed_gui(&default_dir) {
            if let Err(e) = launch_gui(&default_dir) {
                show_error(&e);
            }
            return;
        }

        // 3. First-run web bootstrapper: let user pick install folder (defaults to %LOCALAPPDATA%\Solbreaker)
        let Some(install_dir) = choose_install_dir(&default_dir) else {
            return;
        };
        if has_installed_gui(&install_dir) {
            if install_dir != default_dir {
                let _ = fs::create_dir_all(&default_dir);
                let _ = fs::write(&pointer_file, install_dir.to_string_lossy().as_bytes());
            }
            if let Err(e) = launch_gui(&install_dir) {
                show_error(&e);
            }
            return;
        }
        if let Err(e) = run_bootstrap_install(install_dir.clone()) {
            show_error(&e);
            return;
        }
        if install_dir != default_dir {
            let _ = fs::create_dir_all(&default_dir);
            let _ = fs::write(&pointer_file, install_dir.to_string_lossy().as_bytes());
        }
        if let Err(e) = launch_gui(&install_dir) {
            show_error(&e);
        }
    }
}

fn main() {
    #[cfg(windows)]
    win::entry();
    #[cfg(not(windows))]
    eprintln!("Solbreaker.exe launcher is for Windows.");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cancelled_install_removes_only_its_own_scratch_directory() {
        let parent = InstallScratch::create(&std::env::temp_dir()).unwrap();
        let old = parent.0.join("_stage");
        std::fs::create_dir(&old).unwrap();
        std::fs::write(old.join("keep"), b"keep").unwrap();
        let other = InstallScratch::create(&parent.0).unwrap();
        let scratch = InstallScratch::create(&parent.0).unwrap();
        let path = scratch.0.clone();
        std::fs::write(path.join("download.zip"), b"partial").unwrap();
        std::fs::create_dir(path.join("payload")).unwrap();
        drop(scratch);
        assert!(!path.exists());
        assert!(other.0.exists());
        assert!(old.join("keep").exists());
    }

    #[test]
    fn parses_release_json_assets() {
        let sample = r#"{
            "tag_name": "v0.7.0",
            "assets": [
                {"name": "Solbreaker-0.7.0-server-windows-x64.zip", "browser_download_url": "https://github.com/unisequence/Solbreaker/releases/download/v0.7.0/Solbreaker-0.7.0-server-windows-x64.zip"},
                {"name": "Solbreaker-0.7.0-windows-x64.zip", "browser_download_url": "https://github.com/unisequence/Solbreaker/releases/download/v0.7.0/Solbreaker-0.7.0-windows-x64.zip"},
                {"name": "SHA256SUMS.txt", "browser_download_url": "https://github.com/unisequence/Solbreaker/releases/download/v0.7.0/SHA256SUMS.txt"}
            ]
        }"#;
        let (url, name, sums) = parse_release_assets(sample, "0.6.1").unwrap();
        assert_eq!(name, "Solbreaker-0.7.0-windows-x64.zip");
        assert!(url.ends_with("/Solbreaker-0.7.0-windows-x64.zip"));
        assert!(sums.ends_with("/SHA256SUMS.txt"));
        assert!(parse_release_assets(sample, "0.8.0-alpha.1").is_none());
    }

    #[test]
    fn preview_installer_needs_its_own_archive_and_checksum() {
        let v = "0.8.0-alpha.1";
        assert_eq!(release_api_url(v), format!("{RELEASES}/tags/v{v}"));
        assert_eq!(release_api_url("0.7.4"), format!("{RELEASES}/latest"));
        let url = format!("{DOWNLOADS}{v}/Solbreaker-{v}-windows-x64.zip");
        let sums = format!("{DOWNLOADS}{v}/SHA256SUMS");
        let json = format!(r#"[{{"browser_download_url":"{url}"}},{{"browser_download_url":"{sums}"}}]"#);
        assert_eq!(parse_release_assets(&json, v).unwrap().0, url);
        for bad in [json.replace(&sums, ""), json.replace(&sums, &format!("{DOWNLOADS}0.7.4/SHA256SUMS")),
                    json.replace("github.com", "example.org"), json.replace("windows-x64", "server-windows-x64")] {
            assert!(parse_release_assets(&bad, v).is_none());
        }
    }

    #[test]
    fn parses_sha256sums_line() {
        let sums = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa  Solbreaker-0.7.0-windows-x64.zip\n\
                    bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb *other.zip\n";
        assert_eq!(
            parse_sha256_for(sums, "Solbreaker-0.7.0-windows-x64.zip").as_deref(),
            Some("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
        );
        assert_eq!(parse_sha256_for(sums, "missing.zip"), None);
    }
}
