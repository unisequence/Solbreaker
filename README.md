# Solbreaker

![Solbreaker](solbreaker/assets/launcher-cover.png)

<!-- release-download:start -->
[Download 0.8.0-alpha.3](https://github.com/unisequence/Solbreaker/releases/tag/v0.8.0-alpha.3)
<!-- release-download:end -->

[All releases](https://github.com/unisequence/Solbreaker/releases) ·
[Руководство на русском](README.ru.md) ·
[Report a bug](https://github.com/unisequence/Solbreaker/issues/new/choose)

**0.8.0-alpha.2** targets WoT Blitz **11.22.0.1379_7407169**. The stable 0.7.4 release uses Blitz 11.21. If you already play on 0.7.4, [upgrade your existing installation](docs/INSTALL.md#upgrading-from-blitz-1121) to reuse your game files and keep your profile and mods.

Host your own WoT Blitz server with all tanks, 1,078 camouflages and 56 attachments unlocked. Play 7×7 bot battles, training rooms, Tank Football and **Proving Ground**. Custom tank presets and sandbox controls for flight, target spawning, teleportation and time stop are available from the start.

For a fresh 11.22 install, open the **0.8.0-alpha.2** pre-release under [All releases](https://github.com/unisequence/Solbreaker/releases) and download **`Solbreaker.exe`** from **Assets**.

## Getting started on Windows 10 & 11

You need any Steam account (WoT Blitz is free-to-play) and **25 GB free on one drive**. The launcher downloads the compatible Blitz 11.22 build (~21 GB) directly from Valve servers — your regular Blitz install stays untouched.

1. Run **`Solbreaker.exe`**, pick a folder on a drive with ~25 GB free, and click **Install Solbreaker**.
   *(If Windows shows a blue SmartScreen prompt, that is standard for open-source executables without a paid Microsoft signature. Click **More info → Run anyway**.)*
2. In the launcher, click **Download game via Steam** → **Download automatically (Steam QR)**.
3. Open the Steam app on your phone, tap the **Steam Guard** shield icon at the bottom, scan the QR code on screen, and confirm sign-in. No password is requested and the temporary session is deleted right after download.
4. Wait for **Build verified** and click **Use this build**. On **Server on this computer**, click **Next** → **Prepare**. Nothing else needs to be configured for solo play.
5. When **All set** appears, click **Play**. If your keyboard has no number pad on the right, first click **Done → Solbreaker Features → Laptop → Close**, then **Play**. Minimize the launcher while playing — closing it stops your local server.
6. On the in-game login screen, click **Create account**. Enter any email (no verification needed), a 3–24 character Latin nickname (`A–Z`, `0–9`, `_`), and a new password. Do not enter your real Blitz credentials.

## How to fly in battle

Pick any tank in the garage, switch the mode next to **Battle!** to **Proving Ground** (for practice) or **Bot Battle**, and enter the match.

- **Toggle flight**: **Num 2** (or **F2** on the Laptop layout). `Num 2` is the `2` key on the right-hand number pad; if it does not respond, turn **Num Lock** on.
- **Ascend & move**: hold **Space** to climb, steer with **W A S D**, descend with **Ctrl**. Turn flight off near the ground so your tank does not fall.

All other keys (teleport, targets, time stop, double salvo, Tank Football) are always one click away via **Solbreaker Features** in the launcher, and can be rebound in game under **Settings → Controls → Solbreaker Sandbox**.

<details>
<summary>No phone nearby (download via PC Steam)</summary>

Sign in to Steam on your PC. In the Solbreaker download window, expand **No phone? Download via PC Steam or pick a folder** and click **Open Steam console** — the command is copied automatically.

Paste it into the Steam console (**Ctrl + V**), press **Enter**, and wait for `Depot download complete`. Return to Solbreaker, click **Verify files**, and continue from step 4.

</details>

<details>
<summary>I already downloaded the game, but I see “Download game via Steam” again</summary>

If you already verified the build and clicked **Use this build**, then closed setup before preparation finished, just click **Download game via Steam** again. The launcher detects the verified files and jumps straight to preparation. If the download was interrupted earlier, the button will offer **Resume download**.

</details>

<details>
<summary>Do I need the extra 22 GB World of Tanks pack, and where do mods go?</summary>

All Blitz 11.22 tanks, built-in modes, and camouflages work immediately — the extra **22 GB World of Tanks** pack is not required to play. If you want the 6 WoT PC branches (or want to join a server/replay that enables them), install them later via **WoT vehicles (optional)…** on the home screen.

Extra community packs (`.sbpack` skins, audio, or custom vehicles) can be installed and removed with automatic rollback under **Mods → Install .sbpack…**.

</details>

<details>
<summary>If Windows Defender removed a file</summary>

Solbreaker places a [`d3d11.dll`](docs/CLIENT_PATCHES.md) proxy next to the stock `wotblitz.exe` to patch the game in memory without modifying the executable on disk. Antivirus software occasionally flags memory proxies. Check Windows Defender Protection History: if a file was quarantined, restore it or reinstall Solbreaker from [official GitHub Releases](https://github.com/unisequence/Solbreaker/releases).

</details>

## Multiplayer, Linux & updates

- **Hangars** — close the game and open **Settings → Gameplay & Graphics → Hangar** to select a built-in scene, download one historical hangar or [import your own](docs/INSTALL.md#hangars).

- **Play with friends / LAN / VPN** — open **Multiplayer** in the sidebar (LAN, Tailscale/VPN, or direct hosting; see [docs/SERVER.md](docs/SERVER.md)).
- **Linux, WSL2 & portable `.zip` install** — see [docs/INSTALL.md](docs/INSTALL.md).
- **Updating** — close the game and click the version button at the bottom of the sidebar (or **Settings → Install from file…** for offline `.zip` archives).
- **Technical docs** — [Arena physics (Rust/Rapier3D)](docs/NATIVE_PHYSICS.md), [Client patches (`d3d11.dll`)](docs/CLIENT_PATCHES.md), [Modding & `.sbpack` guide for AI agents](docs/modding/SKILL.md), [Changelog](CHANGELOG.md).

## License

Solbreaker's own code is licensed under **AGPL-3.0-only** ([LICENSE](LICENSE)). Third-party dependency notices are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
