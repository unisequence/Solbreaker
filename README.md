# Solbreaker

![Solbreaker](solbreaker/assets/launcher-cover.png)

A self-hosted multiplayer tank server with a desktop launcher and terminal interface.
**Compatible with build 11.21.0.1235_7376187.**

<!-- release-download:start -->
[Download 0.6.0-rc.6](https://github.com/unisequence/Solbreaker/releases/tag/v0.6.0-rc.6)
<!-- release-download:end -->

[All releases](https://github.com/unisequence/Solbreaker/releases) ·
[Report a bug](https://github.com/unisequence/Solbreaker/issues/new/choose) ·
[Руководство на русском](README.ru.md)

Solbreaker provides accounts, a garage, training rooms, 7×7 bot battles, base
capture, supremacy, special modes and post-battle results. Run a local server
for yourself, host over LAN/VPN, or connect to someone else's host. Tanks, maps
and bot settings are picked inside the game.

**Proving Ground** is available from the hangar and in training rooms for testing
suspension, gunnery and ability combinations.

Back up server data before updating. Solbreaker does not ship game assets —
setup reads your compatible 11.21 copy, creates a separate client and installs
the in-memory [`d3d11.dll`](docs/CLIENT_PATCHES.md) proxy next to the stock
`wotblitz.exe` without modifying the executable on disk.

## Start playing

### Windows x64

1. Download `Solbreaker-<version>-windows-x64.zip` from the release page.
2. Extract it into a writable folder and open **`launch-gui.vbs`**.
3. Click **Set up game**, pick your compatible game folder and a separate
   destination for the Solbreaker client.
4. Choose **On this computer** for a local server or **On another server** to
   connect to a friend's host. Finish setup and click **Play**. For a local
   server you can click **Prepare maps** first; the launcher shows progress and
   you can launch the game while preparation finishes in the background.

If the client is missing the World of Tanks vehicles, the launcher opens the installer
before Play. Download the packages through Steam or select `ru/res/packages`
from an existing World of Tanks installation. The size depends on the current Steam depot.

The Windows archive bundles a private Python runtime, GUI/TUI dependencies and
all five native DLLs (four Rust simulation libraries plus `d3d11.dll`). No
separate Python, Rust or WSL install is required. Use `launch-tui.cmd` for the
terminal interface, or **Settings → Create desktop shortcut** for a shortcut.
If you already have a verified 11.21 copy on disk, Steam is not required.

If you need to fetch the pinned build, the wizard opens Steam Console and copies
the depot command. Wait for `Depot download complete`, then verify the files in
the wizard. The depot is ~21 GiB (~30 min at 100 Mbps before verification). On
Windows, allow ~45 GiB if the depot and prepared client share a disk, or ~22 GiB
on the target disk if the depot is already downloaded.

If Steam says the depot is unavailable, check account access and retry the exact
command from the wizard. For repeated download errors, see
[Steam's download troubleshooting](https://help.steampowered.com/en/faqs/view/21F5-8D5D-0141-7A5E).
On a SHA-256 mismatch, re-verify the source folder and retry preparation into a
fresh client directory.

### Linux x86-64

Install Python 3.11+, its development headers, a C/C++ toolchain and Rust 1.85+.
If you also build a Linux game client from source, install `clang` and `lld` for
compiling `d3d11.dll`. On Debian/Ubuntu:

```sh
sudo apt install python3 python3-venv python3-dev build-essential pkg-config curl clang lld
```

Install Rust via [rustup](https://rust-lang.org/tools/install/) if needed,
extract `Solbreaker-*-linux-x86_64.zip`, enter `Solbreaker` and run:

```sh
./launch-gui.sh
```

The launcher installs Python dependencies and walks through setup. For the game
client, select your Steam folder and Proton runtime. Keep the original game
folder in place — the prepared client symlinks its large assets.

### Updating

Close the game, stop your local server and click **Update** in the launcher
sidebar. The launcher downloads the matching GitHub release, verifies SHA-256
and restarts itself while keeping your settings, client and server data.

For a manual update (or if an update was interrupted):

1. Extract the new Windows x64 or source archive into a separate folder.
2. Copy `runtime/manager.json` from the old folder to the same path in the new
   one (or point **Settings** to your existing client and server data folders).
3. On Linux with a local server, run `./.venv/bin/python tools/build_native.py`
   after the first launcher start.

If an update fails mid-way, check `runtime/launcher-update.log` and the
[recovery steps in Russian](docs/INSTALL.ru.md#если-обновление-прервалось).

### Play with a friend

1. **Host.** Open **My server → Set up LAN / VPN access**, choose the network
   adapter and start the server.
2. **Player.** Choose **On another server** in the wizard and pick the host from
   discovered servers. An existing client can switch between local and remote
   servers through the wizard while the game is closed.

Discovery uses IPv4 broadcast on LAN and direct peer queries when the local
Tailscale client is active. If the network blocks discovery, export
`connection.json` via **My server → Share connection**. For direct internet
play, configure HTTPS, a reachable public IPv4, the two UDP ports and the access
list ([network guide in Russian](docs/SERVER.ru.md#сеть-и-https)).

### Server only

The server needs the compatible 11.21 assets even without a local client, but
does not need Steam or a graphical session.

```sh
./setup.sh --game /path/to/owned/game
./start-server.sh --state data --log-file data/server.log
```

On Windows, run `setup.ps1 -Game 'D:\Games\CompatibleBuild'` and
`start-server.ps1`. See the [dedicated server guide in Russian](docs/SERVER.ru.md#комплект-выделенного-сервера)
for dedicated archives and selective Steam downloads (~1.06 GB instead of 21 GiB).
The initial account is written to `data/private/initial-login.txt`; players can
also register inside the game.

## What is included

- Unified 6DOF vehicle and collision physics in Rust (Rapier3D), 60 Hz simulation
  tick and 15 Hz bot decisions. See [Arena physics](docs/NATIVE_PHYSICS.md).
- GUI (Russian/English) and TUI launchers.
- Local and remote server profiles, in-game registration and backups.
- Bot navigation, combat maneuvers, battle modes and post-battle results.
- Optional `--diagnostic-log` traces for bug reports.

Internal damage-module coverage is still partial, and edge cases in bot
decisions or map geometry can still show up.

## Report a problem

Open an [issue](https://github.com/unisequence/Solbreaker/issues/new/choose) with
your Solbreaker version, OS, reproduction steps, and (for battle bugs) the map
and tank. A short replay or log excerpt helps — strip passwords and tokens, and
do not upload databases, backups or game files.

```sh
./start-server.sh --state data --log-file data/server.log --diagnostic-log
```

Security issues go through [private vulnerability reporting](SECURITY.md).
Contribution notes are in [CONTRIBUTING.md](CONTRIBUTING.md).

## License and credits

Solbreaker's own code is licensed under **AGPL-3.0-only** ([LICENSE](LICENSE)).
Release archives include sources and build scripts. Third-party components keep
their own licenses — see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and
[licenses](licenses/README.md).

This is an independent community project; game files are obtained separately.
Compatibility research, libraries and AI-assisted development/artwork are
documented in [Sources and credits](docs/SOURCES.md).
