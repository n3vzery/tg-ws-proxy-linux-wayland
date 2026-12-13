# TG WS Proxy - Linux / Wayland

[![License](https://img.shields.io/github/license/n3vzery/tg-ws-proxy-linux-wayland?style=flat)](LICENSE) [![CI](https://img.shields.io/github/actions/workflow/status/n3vzery/tg-ws-proxy-linux-wayland/build.yml?style=flat&label=CI)](https://github.com/n3vzery/tg-ws-proxy-linux-wayland/actions/workflows/build.yml)

Версия 1.12.0. Локальный MTProto-прокси для Telegram Desktop на Linux, форк [Flowseal/tg-ws-proxy](https://github.com/Flowseal/tg-ws-proxy) с нативным интерфейсом на GTK4/Adwaita и поддержкой Wayland. Трафик Telegram идёт через WebSocket (TLS) напрямую в дата-центры Telegram, поэтому сторонний прокси-сервер не участвует, а трафик остаётся зашифрованным от конца до конца.

```text
Telegram Desktop -> MTProto proxy (127.0.0.1:1443) -> WebSocket -> Telegram DC
```

**Содержание**

- [Скачать](#скачать)
- [Подключить Telegram Desktop](#подключить-telegram-desktop)
- [Возможности](#возможности)
- [Отличия от upstream](#отличия-от-upstream)
- [Конфигурация](#конфигурация)
- [Запуск из исходников](#запуск-из-исходников)
- [Docker](#docker)
- [Решение проблем](#решение-проблем)
- [Сборка релизного бинарника](#сборка-релизного-бинарника)
- [Участие](#участие)
- [Благодарности](#благодарности)
- [Лицензия](#лицензия)

## Скачать

Готовые сборки лежат на [странице релизов](https://github.com/n3vzery/tg-ws-proxy-linux-wayland/releases):

| Файл | Для чего |
|---|---|
| `TgWsProxy_linux_amd64` | бинарник x86_64, любой дистрибутив |
| `TgWsProxy_linux_amd64.deb` | пакет для Debian / Ubuntu |

Релизному бинарнику нужны системные библиотеки GTK:

```bash
# Arch / CachyOS
sudo pacman -S gtk4 libadwaita libappindicator-gtk3

# Debian / Ubuntu
sudo apt install libgtk-4-1 libadwaita-1-0 libayatana-appindicator3-1
```

Затем запустите его:

```bash
chmod +x TgWsProxy_linux_amd64
./TgWsProxy_linux_amd64
```

Приложение живёт в системном трее. При первом запуске также открывается окно настройки. Меню в трее и окно настроек на русском.

Пользователи Arch и CachyOS могут вместо этого поставить пакет из AUR: [tg-ws-proxy-bin](https://aur.archlinux.org/packages/tg-ws-proxy-bin) или [tg-ws-proxy-git](https://aur.archlinux.org/packages/tg-ws-proxy-git).

```bash
paru -S tg-ws-proxy-bin
```

## Подключить Telegram Desktop

Кликните правой кнопкой по иконке в трее и выберите первый пункт меню ("Open in Telegram"). Telegram получит ссылку `tg://proxy` с уже заполненными хостом, портом и секретом.

Вручную: откройте в Telegram Settings, Advanced, Connection type, Proxy, MTProto и введите:

- Сервер: `127.0.0.1`
- Порт: `1443`
- Секрет: значение из настроек приложения, с префиксом `dd`

Остальные пункты меню в трее копируют ссылку на прокси, перезапускают прокси, открывают редактор настроек, открывают файл лога и завершают приложение.

## Возможности

- Окно настроек на GTK4/Adwaita, иконка в трее отдельным процессом через pystray
- Полная поддержка Wayland, только Linux
- Ядро прокси синхронизировано с upstream v1.12.0: запасной путь через Cloudflare Worker, пул WebSocket-соединений, SNI fronting, HTTP/2 через Cloudflare
- Настройка прокси в Telegram в один клик по ссылке `tg://proxy`
- Необязательный автозапуск при входе в систему через XDG autostart
- Проверка обновлений по релизам этого репозитория на GitHub при запуске, отключается в настройках
- Режим без интерфейса: ядро прокси работает и как обычный CLI, и в Docker

## Отличия от upstream

| | Upstream | Этот форк |
|---|---|---|
| Интерфейс | CustomTkinter | GTK4 + Adwaita |
| Трей | AppIndicator (GTK3) | pystray, отдельный процесс |
| Wayland | Частично | Полная поддержка |
| Платформы | Windows / macOS / Linux | Только Linux |

## Конфигурация

Настройки лежат в `~/.config/TgWsProxy/config.json` (или `$XDG_CONFIG_HOME/TgWsProxy/config.json`). Окно настроек редактирует тот же файл. Значения по умолчанию при чистой установке:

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

Логи пишутся в `~/.config/TgWsProxy/proxy.log`. Поставьте `check_updates` в `false`, чтобы убрать запрос к GitHub releases API при запуске.

## Запуск из исходников

Нужны Python 3.9 или новее и системный стек GTK:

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

Только прокси, без интерфейса:

```bash
pip install -e .
tg-ws-proxy --port 1443 --host 127.0.0.1
```

CLI принимает `--secret` (32 hex-символа, генерируется, если не задан), `--dc-ip DC:IP` (можно повторять), `--cfproxy-domain`, `--cfproxy-worker-domain`, `--no-cfproxy`, `--no-h2`, `--fake-tls-domain`, `--log-file` и `--verbose`. Полный список со значениями по умолчанию: `tg-ws-proxy --help`.

## Docker

```bash
docker build -t tg-ws-proxy .
docker run -p 1443:1443 tg-ws-proxy
```

В контейнере работает прокси без интерфейса. Настраивается переменными `TG_WS_PROXY_HOST`, `TG_WS_PROXY_PORT`, `TG_WS_PROXY_SECRET`, `TG_WS_PROXY_DC_IPS` и `TG_WS_PROXY_CF_WORKER`; полный набор смотрите в [Dockerfile](Dockerfile).

## Решение проблем

Не грузятся фото или видео: в настройках прокси (соответствие DC и IP) оставьте только `4:149.154.167.220`. Если не помогло, очистите поле полностью.

Настройка прокси через Cloudflare, включая свой домен: [docs/CfProxy.md](docs/CfProxy.md).

## Сборка релизного бинарника

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/pip install . "pyinstaller==6.22.3"
.venv/bin/pyinstaller packaging/linux.spec --noconfirm
# result: dist/TgWsProxy
```

Workflow GitHub Actions в [`.github/workflows/build.yml`](.github/workflows/build.yml) собирает бинарник и пакет `.deb`. Запускается только вручную, не по push.

## Участие

Сообщения об ошибках: [GitHub Issues](https://github.com/n3vzery/tg-ws-proxy-linux-wayland/issues).

## Благодарности

- Исходный проект: [Flowseal/tg-ws-proxy](https://github.com/Flowseal/tg-ws-proxy)
- Поддержать автора форка: [docs/Funding.md](docs/Funding.md)

## Лицензия

[MIT](LICENSE)
