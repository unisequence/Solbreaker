# Installing and Running Solbreaker

[Quick start](../README.md) · [Русская версия](INSTALL.ru.md)

## Requirements

- Windows 10/11 (x64) or Linux x86-64. The Windows release bundle includes
  Python 3.12, `DepotDownloader.exe`, and all native DLLs.
- Building from source: Python 3.11+ and Rust/Cargo 1.85+. On Linux, building
  the Windows `d3d11.dll` proxy also requires `clang` and `lld`.
- Your own compatible WoT Blitz build `11.22.0.1379_7407169` (verified by
  SHA-256).
- Linux game client requires Proton and the pinned game files.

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

1. Download **`Solbreaker.exe`** from the **0.8.0-alpha.2** pre-release on
   [GitHub Releases](https://github.com/unisequence/Solbreaker/releases).
   Because the binary is unsigned, Windows may show a blue **SmartScreen**
   prompt — click **More info → Run anyway**.
2. Pick an install folder (defaults to `%LOCALAPPDATA%\Solbreaker`; pick a drive
   with ~25 GB free). `Solbreaker.exe` downloads `Solbreaker-*-windows-x64.zip`,
   verifies SHA-256, extracts it, creates a desktop shortcut and launches the GUI.
3. On first launch, click **Download game via Steam** and scan the QR code in
   the Steam mobile app (or expand **No phone?** for the PC Steam console).
   The launcher uses the active DepotDownloader session to request T49 P
   textures and three optional Blitz 7.8 maps (~92 MiB combined).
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
  --proton /path/to/proton/proton
./start-server.sh --state data --log-file data/server.log
```

Solbreaker creates a separate Proton prefix in `lab-client/runtime/proton/pfx`.
It does not use Steam's `compatdata/444200`. Keep the original 11.22 folder
in place because the Linux client links to its large game assets.

## Hangars

Close the game and open **Settings → Gameplay & Graphics → Hangar**. Choosing
one of the four built-in 11.22 scenes applies it immediately to this client.
Start the game to see it.

For a historical hangar, choose **Download**, confirm the QR prompt in Steam
and wait for verification. Select **Apply** when ready. DepotDownloader only
requests files for the selected scene from depot `444202`. Access to older
manifests depends on Steam and the account license. Initial setup skips these
downloads. Verified files stay in `lab-client/private/hangars`. The displayed
size covers depot files. Allow extra space for the active overlay.

The selection in `manifest.json` carries over to a replacement client offline.
**Reset to default** restores the original scene, both Solbreaker banners and
presets. Steam files and `wotblitz.exe` remain unchanged. The importer converts
older scenes for 11.22 and omits old sound events whose banks are unavailable.
Some effects and lighting differ from the original releases.

**Custom hangar** accepts a trusted folder with one main `.sc2` scene, its
relative assets, a matching `.scg` for external geometry and an optional
`presets.yaml`. Raw and DVPL-wrapped files work. For a game-layout folder or
a resource-only `.sbpack`, place the scene under `Data/3d/Maps/<name>/` and
presets under `Data/3d/Configs/Presets/<name>/`. Leave unrelated patches out
of the pack. Compatibility depends on the scene version. Pre-Steam hangars may
need export to a supported SFV2 format first. Only import content you have the
right to use.

Run these commands from the project directory with its Python environment.
For a local depot, pass `--source /path/to/depot` to `download`, pointing
to the directory containing `Data`.

```sh
python -m solbreaker hangar list --lab ./lab-client
python -m solbreaker hangar apply dune_2026 --lab ./lab-client
python -m solbreaker hangar download premium_2018 --lab ./lab-client
python -m solbreaker hangar apply premium_2018 --lab ./lab-client
python -m solbreaker hangar apply custom --source ./my-hangar.sbpack --lab ./lab-client
python -m solbreaker hangar reset --lab ./lab-client
```

## Classic maps from Blitz 7.8

The map picker can show **Lost Temple** (`asia`, 17), **Trial by Fire**
(`ordeal`, 22) and **Mirage** (`lake`, 24). The launcher requests only the
397 listed files (~88 MiB) from Steam app `444200`, depot `444202`, manifest
`1186116999894887093`. They stay in `classic-maps-7.8/Data` next to the
download. A failed optional download leaves the 11.22 build usable.

To install from an existing 7.8 extract, close the game and local server.
Run this from the Solbreaker directory with the project's Python interpreter.

```sh
python -m solbreaker install-classic-maps --lab ./lab-client --source /path/to/7.8
```

Pass the directory **containing** `Data`. The catalog, English and Russian
labels, map folders, related FX and UI files must match the pinned depot.
The inventory is in `solbreaker/assets/classic-7.8-files.json`. If shared
textures are absent, the installer uses local 11.22 replacements and reports
their names under `substitutions`. Reimporting the complete depot restores
the original textures. A checksum mismatch rejects the affected input.

Start the local server with `--resource-client ./lab-client` to use the same
map catalog. A standalone server can instead read `classic-maps-7.8/Data`
beside its state directory or game resources. Each player needs the same
maps installed locally before joining. The server sends no map files.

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
