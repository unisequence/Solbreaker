# Server Hosting and Networking

[Quick start](../README.md) · [Русская версия](SERVER.ru.md)

## Upgrading from 0.7.4

Stop the server and back up its data before upgrading. The launcher leaves the
player database in place during the client upgrade. When version 0.8.0 first
opens an existing garage it saves one snapshot in
`private/accounts-before-11.22.sqlite3`, including committed SQLite WAL data.
On each player's first login the server migrates their engines, research and
ammunition in `private/accounts.sqlite3`. The host handles this for all players.

The snapshot contains private account data. Keep it with your server backup
and never share it. To revert to 0.7.4, stop the server and restore your
compatible 11.21 installation. To restore the database separately, first move
the current `accounts.sqlite3`, `accounts.sqlite3-wal` and `accounts.sqlite3-shm`
files, if present, to a safe place. Copy the snapshot to
`private/accounts.sqlite3`. Later progress remains in the 0.8.0 database only.

## LAN and VPN (Tailscale / ZeroTier / WireGuard)

1. **Host:** while the local server is stopped, open
   **Multiplayer → Set up LAN / VPN access**, choose the network interface and
   start the server.
2. **Client:** click **Connect to a friend's server** (or switch server in the
   top bar of **Play**) and select the discovered host.

Discovery uses IPv4 broadcast on LAN and direct peer queries when Tailscale is
running. If discovery is blocked by the network or firewall, export a connection
profile via **Multiplayer → Share connection** and import it on the client.

## Direct Internet Hosting (HTTPS)

Direct internet play requires:

- A reachable public IPv4 address (if behind CGNAT, use a VPS or shared VPN).
- HTTPS with a valid TLS certificate for the login/API endpoint.
- Two forwarded UDP ports (`login_port`, default `20016`, and `base_port`,
  default `20017`).
- A network TOML profile applied via **Settings → Advanced → Network TOML** (or
  `solbreaker-server` CLI).

See [SERVER.ru.md](SERVER.ru.md) for full TOML examples and firewall snippets.

## Dedicated Server Bundle

Dedicated server archives (`Solbreaker-*-server-linux-x86_64.zip` and
`Solbreaker-*-server-windows-x64.zip`) run without Steam or a GUI.

- **Linux:**
  ```sh
  ./setup.sh --game /path/to/11.22
  ./start-server.sh --state data --log-file data/server.log
  ```
- **Windows:**
  ```powershell
  .\setup.ps1 -Game 'D:\Games\Build-11.22.0.1379_7407169'
  .\start-server.ps1
  ```

The server only needs the server-side subset of 11.22 assets (~1.06 GB via
selective Steam depot download instead of the full 21 GB client). The initial
account credentials are saved in `data/private/initial-login.txt`; players can
also create accounts directly on the in-game login screen.

### Low-RAM VPS (1 GB) & systemd

On small Linux VPS hosts (1 vCPU / 1 GB RAM), run arenas in-process and cap the
map cache:

```sh
SOLBREAKER_OWNER_IPC=inline SOLBREAKER_MAP_CACHE_MIB=128 SOLBREAKER_MAP_PREWARM=0 \
  ./start-server.sh --state data --log-file data/server.log
```

The same preset is available as a checkbox in `./launch-tui.sh`. A ready-to-use
systemd unit is provided in [examples/solbreaker-server.service](../examples/solbreaker-server.service).
