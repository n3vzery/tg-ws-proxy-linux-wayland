# TG WS Proxy - Linux / Wayland

[![License](https://img.shields.io/github/license/n3vzery/tg-ws-proxy-linux-wayland?style=flat)](LICENSE) [![CI](https://img.shields.io/github/actions/workflow/status/n3vzery/tg-ws-proxy-linux-wayland/build.yml?style=flat&label=CI)](https://github.com/n3vzery/tg-ws-proxy-linux-wayland/actions/workflows/build.yml)

Version 1.12.0. A local MTProto proxy for Telegram Desktop on Linux, forked from [Flowseal/tg-ws-proxy](https://github.com/Flowseal/tg-ws-proxy) with a native GTK4/Adwaita interface and Wayland support. It forwards Telegram traffic over WebSocket (TLS) to Telegram datacenters, so no third-party proxy server is involved and the traffic stays encrypted end to end.

```text
Telegram Desktop -> MTProto proxy (127.0.0.1:1443) -> WebSocket -> Telegram DC
```

**Contents**

- [Download](#download)
- [Connect Telegram Desktop](#connect-telegram-desktop)
- [Features](#features)
- [Differences from upstream](#differences-from-upstream)
- [Configuration](#configuration)
- [Run from source](#run-from-source)
- [Docker](#docker)
- [Troubleshooting](#troubleshooting)
- [Build the release binary](#build-the-release-binary)
- [Contributing](#contributing)
- [Acknowledgments](#acknowledgments)
- [License](#license)

## Download

Release builds are on the [releases page](https://github.com/n3vzery/tg-ws-proxy-linux-wayland/releases):

| File | For |
|---|---|
| `TgWsProxy_linux_amd64` | x86_64 binary, any distribution |
| `TgWsProxy_linux_amd64.deb` | Debian / Ubuntu package |

The release binary needs the system GTK libraries:

```bash
# Arch / CachyOS
sudo pacman -S gtk4 libadwaita libappindicator-gtk3

# Debian / Ubuntu
sudo apt install libgtk-4-1 libadwaita-1-0 libayatana-appindicator3-1
```

Then run it:

```bash
chmod +x TgWsProxy_linux_amd64
./TgWsProxy_linux_amd64
```

The app lives in the system tray. On first launch it also opens a setup window. The tray menu and settings window are in Russian.

Arch and CachyOS users can install from the AUR instead: [tg-ws-proxy-bin](https://aur.archlinux.org/packages/tg-ws-proxy-bin) or [tg-ws-proxy-git](https://aur.archlinux.org/packages/tg-ws-proxy-git).

```bash
paru -S tg-ws-proxy-bin
```

## Connect Telegram Desktop

Right-click the tray icon and pick the first menu item ("Open in Telegram"). It hands Telegram a `tg://proxy` link with the host, port and secret already filled in.

To set it up by hand, go to Telegram Settings, Advanced, Connection type, Proxy, MTProto, and enter:

- Server: `127.0.0.1`
- Port: `1443`
- Secret: the value from the app settings, with the `dd` prefix

The rest of the tray menu copies the proxy link, restarts the proxy, opens the settings editor, opens the log file, and quits the app.

## Features

- GTK4/Adwaita settings window, tray icon in a separate process via pystray
- Full Wayland support, Linux only
- Proxy core synced with upstream v1.12.0: Cloudflare Worker fallback, WebSocket connection pool, SNI fronting, HTTP/2 through Cloudflare
- One-click proxy setup in Telegram through a `tg://proxy` link
- Optional autostart on login through XDG autostart
- Update check against this repository's GitHub releases on startup, can be turned off in settings
- Headless mode: the proxy core also runs as a plain CLI, and in Docker

## Differences from upstream

| | Upstream | This fork |
|---|---|---|
| UI | CustomTkinter | GTK4 + Adwaita |
| Tray | AppIndicator (GTK3) | pystray, separate process |
| Wayland | Partial | Full support |
| Platforms | Windows / macOS / Linux | Linux only |

## Configuration

Settings live in `~/.config/TgWsProxy/config.json` (or `$XDG_CONFIG_HOME/TgWsProxy/config.json`). The settings window edits the same file. Defaults on a fresh install:

```json
{
  "host": "127.0.0.1",
  "port": 1443,
  "secret": "generated on first run",
  "dc_ip": ["2:149.154.167.220", "4:149.154.167.220"],
  "cfproxy": true,
  "h2": true,
  "cfproxy_user_domain": [],
  "cfproxy_worker_domain": [],
  "force_test_dc": false,
  "no_secure": false,
  "check_updates": true,
  "autostart": false
}
```

Logs go to `~/.config/TgWsProxy/proxy.log`. Set `check_updates` to `false` to stop the startup request to the GitHub releases API.

## Run from source

Requires Python 3.9 or newer plus the system GTK stack:

```bash
# Arch / CachyOS
sudo pacman -S python python-gobject gtk4 libadwaita libappindicator-gtk3

# Debian / Ubuntu
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 libgtk-4-dev libadwaita-1-dev

git clone https://github.com/n3vzery/tg-ws-proxy-linux-wayland.git
cd tg-ws-proxy-linux-wayland
pip install -e .
tg-ws-proxy-tray-linux
```

Proxy only, no GUI:

```bash
pip install -e .
tg-ws-proxy --port 1443 --host 127.0.0.1
```

The CLI takes `--secret` (32 hex characters, generated when omitted), `--dc-ip DC:IP` (repeatable), `--cfproxy-domain`, `--cfproxy-worker-domain`, `--no-cfproxy`, `--no-h2`, `--fake-tls-domain`, `--log-file` and `--verbose`. Run `tg-ws-proxy --help` for the full list with defaults.

## Docker

```bash
docker build -t tg-ws-proxy .
docker run -p 1443:1443 tg-ws-proxy
```

The container runs the headless proxy. `TG_WS_PROXY_HOST`, `TG_WS_PROXY_PORT`, `TG_WS_PROXY_SECRET`, `TG_WS_PROXY_DC_IPS` and `TG_WS_PROXY_CF_WORKER` configure it; see the [Dockerfile](Dockerfile) for the full set.

## Troubleshooting

Photos or videos not loading: in the proxy settings (DC to IP mapping), keep only `4:149.154.167.220`. If that does not help, clear the field completely.

Cloudflare proxy setup, including running your own domain: [docs/CfProxy.md](docs/CfProxy.md).

## Build the release binary

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/pip install . "pyinstaller==6.22.3"
.venv/bin/pyinstaller packaging/linux.spec --noconfirm
# result: dist/TgWsProxy
```

The GitHub Actions workflow in [`.github/workflows/build.yml`](.github/workflows/build.yml) builds the binary and the `.deb` package. It runs on manual dispatch only, not on push.

## Contributing

Bug reports go to [GitHub Issues](https://github.com/n3vzery/tg-ws-proxy-linux-wayland/issues).

## Acknowledgments

- Original project: [Flowseal/tg-ws-proxy](https://github.com/Flowseal/tg-ws-proxy)
- Support the fork author: [docs/Funding.md](docs/Funding.md)

## License

[MIT](LICENSE)
