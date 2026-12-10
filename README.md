# TG WS Proxy - Linux / Wayland

**Версия 1.12.0**, форк [Flowseal/tg-ws-proxy](https://github.com/Flowseal/tg-ws-proxy) с нативным **GTK4 / Adwaita** интерфейсом и поддержкой **Wayland**.

Локальный MTProto-прокси для Telegram Desktop. Перенаправляет трафик через WebSocket (TLS) к датацентрам Telegram. Данные остаются зашифрованными, сторонние серверы не нужны.

```
Telegram Desktop → MTProto Proxy (127.0.0.1:1443) → WebSocket → Telegram DC
```

## Чем отличается от оригинала

| | Оригинал | Этот форк |
|---|---|---|
| UI | CustomTkinter | **GTK4 + Adwaita** |
| Трей | AppIndicator (GTK3) | **pystray** (отдельный процесс) |
| Wayland | частично | **полная поддержка** |
| Платформы | Win / macOS / Linux | **только Linux** |

Ядро прокси синхронизировано с upstream **v1.12.0**: CF Worker, пул WebSocket, SNI fronting, улучшенный fallback, HTTP/2 через Cloudflare.

## Скачать

Готовые сборки на [странице релизов](https://github.com/n3vzery/tg-ws-proxy-linux-wayland/releases):

- **`TgWsProxy_linux_amd64`**: бинарник для x86_64 (любой дистрибутив)
- **`TgWsProxy_linux_amd64.deb`**: пакет для Debian / Ubuntu

```bash
chmod +x TgWsProxy_linux_amd64
./TgWsProxy_linux_amd64
```

### Arch / CachyOS

Пакеты в AUR: [tg-ws-proxy-bin](https://aur.archlinux.org/packages/tg-ws-proxy-bin), [tg-ws-proxy-git](https://aur.archlinux.org/packages/tg-ws-proxy-git)

```bash
paru -S tg-ws-proxy-bin
```

## Быстрый старт

1. Запустите приложение, оно появится в **системном трее**
2. При первом запуске откроется окно с инструкцией
3. Подключите Telegram:

**Автоматически:** ПКМ по иконке в трее → **«Открыть в Telegram»**

**Вручную:** Telegram → Настройки → Продвинутые → Тип подключения → Прокси → MTProto:
- Сервер: `127.0.0.1`
- Порт: `1443`
- Secret: из настроек приложения (с префиксом `dd`)

### Меню трея

- **Открыть в Telegram**: настроить прокси через `tg://proxy`
- **Скопировать ссылку**
- **Перезапустить прокси**
- **Настройки...**: GUI-редактор конфигурации
- **Открыть логи**
- **Выход**

## Системные зависимости

Для бинарника из релиза нужны только системные библиотеки:

```bash
# Arch / CachyOS
sudo pacman -S gtk4 libadwaita libappindicator-gtk3

# Debian / Ubuntu
sudo apt install libgtk-4-1 libadwaita-1-0 libayatana-appindicator3-1
```

## Установка из исходников

### Tray-приложение (GTK4)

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

### Только прокси (без GUI)

```bash
pip install -e .
tg-ws-proxy --port 1443 --host 127.0.0.1
```

### Сборка бинарника

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/pip install . "pyinstaller>=6.21.0"
.venv/bin/pyinstaller packaging/linux.spec --noconfirm
# результат: dist/TgWsProxy
```

## Не грузит фото / видео?

В настройках прокси (DC → IP) оставьте только `4:149.154.167.220`. Если не помогло, очистите поле полностью.

Подробнее про CF-прокси: [docs/CfProxy.md](docs/CfProxy.md)

## Конфигурация

Файл: `~/.config/TgWsProxy/config.json`

```json
{
  "host": "127.0.0.1",
  "port": 1443,
  "secret": "...",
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

Логи: `~/.config/TgWsProxy/proxy.log`

## Docker

```bash
docker build -t tg-ws-proxy .
docker run -p 1443:1443 tg-ws-proxy
```

Подробнее: переменные `TG_WS_PROXY_HOST`, `TG_WS_PROXY_PORT`, `TG_WS_PROXY_SECRET`, `TG_WS_PROXY_CF_WORKER` в [Dockerfile](Dockerfile).

## Автоматическая сборка

GitHub Actions workflow [`.github/workflows/build.yml`](.github/workflows/build.yml) собирает бинарник и `.deb` при ручном запуске.

## Благодарности

- Оригинальный проект: [Flowseal/tg-ws-proxy](https://github.com/Flowseal/tg-ws-proxy)
- Поддержать автора форка: [docs/Funding.md](docs/Funding.md)

## Лицензия

[MIT](LICENSE)