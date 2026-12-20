# Installing and Running Solbreaker

[Quick start](../README.md) · [Русская версия](INSTALL.ru.md)

## Requirements

- Windows 10/11 (x64) or Linux x86-64. The Windows release bundle includes
  Python 3.12, `DepotDownloader.exe`, and all native DLLs.
- Building from source: Python 3.11+ and Rust/Cargo 1.85+. On Linux, building
  the Windows `d3d11.dll` proxy also requires `clang` and `lld`.
- Your own compatible WoT Blitz build `11.22.0.1379_7407169` (verified by
  SHA-256).
- Linux game client requires Steam and Proton.

## Upgrading from Blitz 11.21

1. Close the game and stop your local server. Back up the server data and your
   client profile before trying the alpha. On first login the server converts
   engines, research and ammunition layouts to the 11.22 catalog. It also
   [takes a snapshot of the old database](SERVER.md#upgrading-from-074).
2. In the 0.7.4 launcher select **Update channel → Preview → Check for updates**.
   You can also use **Install from file…** with the matching Solbreaker release
   ZIP for your platform. Reopen the launcher with the same installation paths.
3. Click **Update to 11.22**. Choose **Update via Steam QR** to have
   DepotDownloader check the old files and download missing chunks. If you have
   build `11.22.0.1379_7407169`, choose **Use local 11.22 files** and select
   the folder containing `wotblitz.exe`. The launcher reads that folder without
   changing it. If you have a custom voice pack or missing files, the launcher
   offers **Get missing files via Steam QR**. It keeps the verified files for
   this upgrade and retrieves the missing originals for the separate Solbreaker
   client. You can cancel to stay offline.
4. The launcher checks the complete build, reapplies its DLL, interface and
   map patches, restores complete WoT PC imports and reinstalls saved
   `.sbpack` archives in order. If you only had a managed depot, finish client
   setup in the wizard. Otherwise click
   **Play**. A remote server must also use the 11.22 release.

The download size depends on the files you have. Leave room for changed files
and temporary copies. Keeping everything on one drive allows the launcher to
share unchanged files where the filesystem supports hard links. Manually edited
game resources that conflict with the new build are saved in
`private/overrides-11.21` under the client installation. If an archive is
missing or damaged, restore it from your backup and retry. After an interruption,
reopen the same installation and click **Update to 11.22** again.

## Windows (Native)

1. Download **`Solbreaker.exe`** from the **0.8.0-alpha.1** pre-release on
   [GitHub Releases](https://github.com/unisequence/Solbreaker/releases).
   Because the binary is unsigned, Windows may show a blue **SmartScreen**
   prompt — click **More info → Run anyway**.
2. Pick an install folder (defaults to `%LOCALAPPDATA%\Solbreaker`; pick a drive
   with ~25 GB free). `Solbreaker.exe` downloads `Solbreaker-*-windows-x64.zip`,
   verifies SHA-256, extracts it, creates a desktop shortcut and launches the GUI.
3. On first launch, click **Download game via Steam** and scan the QR code in
   the Steam mobile app (or expand **No phone?** for the PC Steam console).
   Classic T49 P textures (~4 MB) download and apply automatically in the same
   session.
4. On the same NTFS drive, the build and client share unchanged files via
   hardlinks (~23 GB total). Installing across two different drives requires
   ~45 GB during copying.
5. Optional **World of Tanks (~22 GB)** vehicles can be installed later from the
   home screen. Without them, base Blitz 11.22 runs normally, but servers or
   replays using WoT PC branches will be incompatible.
6. On the in-game login screen, click **Create account**, enter any email (no
   verification needed), a 3–24 character Latin nickname (`A–Z`, `0–9`, `_`) and
   a new password.

For a portable manual install, extract `Solbreaker-*-windows-x64.zip` into a
writable folder and run `Solbreaker.exe` inside (or `launch-tui.cmd` for the
terminal UI).

## Linux (x86-64)

On Debian/Ubuntu:

```sh
sudo apt update
sudo apt install python3 python3-venv python3-dev build-essential pkg-config curl clang lld
```

Install Rust 1.85+ via [rustup](https://rust-lang.org/tools/install/), extract
`Solbreaker-*-linux-x86_64.zip` and run `./launch-gui.sh`, or set up from the
terminal:

```sh
./setup.sh --game /path/to/owned/game \
  --client ./lab-client \
  --proton /path/to/proton/proton \
  --steam "$HOME/.local/share/Steam"
./start-server.sh --state data --log-file data/server.log
```

On Linux, large game assets are symlinked — keep the original 11.22 folder in
place.

## If an update was interrupted

1. Check `runtime/launcher-update.log` for the exact error.
2. Make sure the game (`wotblitz.exe`) and local server are closed.
3. Download the latest `Solbreaker-*-windows-x64.zip` (or `source.zip`) from
   [Releases](https://github.com/unisequence/Solbreaker/releases/latest) and
   extract it into a clean folder.
4. Copy `runtime/manager.json` from the old folder to the new one (or point
   **Settings** to your existing `lab-client` and `data` folders). Your accounts,
   client and server data remain intact.
5. On Linux with a local server, run `./.venv/bin/python tools/build_native.py`
   after the first start.
