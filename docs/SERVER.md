# Server Hosting and Networking

[Quick start](../README.md) · [Русская версия](SERVER.ru.md)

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
  ./setup.sh --game /path/to/11.21
  ./start-server.sh --state data --log-file data/server.log
  ```
- **Windows:**
  ```powershell
  .\setup.ps1 -Game 'D:\Games\Build-11.21.0.1235_7376187'
  .\start-server.ps1
  ```

The server only needs the server-side subset of 11.21 assets (~1.06 GB via
selective Steam depot download instead of the full 21 GB client). The initial
account credentials are saved in `data/private/initial-login.txt`; players can
also create accounts directly on the in-game login screen.
