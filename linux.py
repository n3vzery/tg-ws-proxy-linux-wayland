from __future__ import annotations

import locale
import os
import subprocess
import sys
import threading
import traceback
from pathlib import Path
from typing import Optional

try:
    locale.setlocale(locale.LC_ALL, "")
except locale.Error:
    os.environ.setdefault("LC_ALL", "C")

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("AyatanaAppIndicator3", "0.1")
try:
    gi.require_version("Dbusmenu", "0.4")
except ValueError:
    pass
from gi.repository import Adw, Gio, GLib  # noqa: E402

import pyperclip  # noqa: E402

from proxy import get_link_host  # noqa: E402

from utils.tray_common import (  # noqa: E402
    APP_NAME,
    DEFAULT_CONFIG,
    FIRST_RUN_MARKER,
    LOG_FILE,
    acquire_lock,
    bootstrap,
    check_ipv6_warning,
    ensure_dirs,
    get_icon_path,
    load_config,
    log,
    maybe_notify_update,
    release_lock,
    restart_proxy,
    start_proxy,
    stop_proxy,
    tg_proxy_url,
)
from ui.gtk_tray_ui import (  # noqa: E402
    FirstRunWindow,
    ProxySettingsWindow,
    ask_yes_no_from_thread,
    show_error,
    show_error_from_thread,
    show_info,
    show_info_from_thread,
)

_config: dict = {}
_exiting = False


class TgWsProxyApp(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id="com.tgwsproxy.app",
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )
        self._settings_window: Optional[ProxySettingsWindow] = None
        self._indicator = None

    def do_startup(self) -> None:
        GLib.log_set_handler(
            "Adwaita",
            GLib.LogLevelFlags.LEVEL_WARNING | GLib.LogLevelFlags.LEVEL_CRITICAL,
            lambda *args: None,
        )

        Adw.Application.do_startup(self)

        style_manager = self.get_style_manager()
        style_manager.set_color_scheme(Adw.ColorScheme.PREFER_LIGHT)

        actions = {
            "open-telegram": self._on_open_in_telegram,
            "copy-link": self._on_copy_link,
            "restart": self._on_restart,
            "settings": self._on_edit_config,
            "open-logs": self._on_open_logs,
            "quit": self._on_quit,
        }
        for name, callback in actions.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)

    def do_activate(self) -> None:
        Adw.Application.do_activate(self)
        self.hold()

        log.info("Activating application")
        start_proxy(_config, show_error_from_thread)
        maybe_notify_update(_config, lambda: _exiting, ask_yes_no_from_thread)
        self._setup_indicator()

        is_first_run = not FIRST_RUN_MARKER.exists()
        log.info("Check first run: %s", is_first_run)
        self._show_first_run()

        if self._indicator is None:
            log.warning("System tray indicator could not be initialized")
            if not is_first_run:
                log.info(
                    "Not first run and no tray, showing settings window as fallback"
                )
                self._on_edit_config()

        check_ipv6_warning(show_info_from_thread)

    def _setup_indicator(self) -> None:
        log.info("Starting tray indicator setup")
        try:
            from gi.repository import AyatanaAppIndicator3 as AppIndicator

            log.info("AyatanaAppIndicator3 imported successfully")
        except ImportError as e:
            log.warning("AyatanaAppIndicator3 not available: %s; tray icon disabled", e)
            return

        icon_path = get_icon_path()
        log.info(
            "Icon path from get_icon_path(): %s (exists=%s)",
            icon_path,
            icon_path.exists(),
        )

        if not icon_path.exists() or icon_path.stat().st_size < 1000:
            icon_path = self._generate_icon()
            log.info("Generated fallback icon: %s", icon_path)

        self._indicator = AppIndicator.Indicator.new(
            APP_NAME,
            APP_NAME.lower(),
            AppIndicator.IndicatorCategory.APPLICATION_STATUS,
        )
        self._indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
        log.info("AppIndicator created, status set to ACTIVE")

        if icon_path and icon_path.exists():
            log.info(
                "Setting icon: path=%s, parent=%s, stem=%s",
                icon_path,
                icon_path.parent,
                icon_path.stem,
            )
            try:
                self._indicator.set_icon_full(str(icon_path), APP_NAME)
                log.info("Icon set with absolute path approach")
            except Exception as e:
                log.warning(
                    "Absolute path icon failed (%s), trying theme path approach", e
                )
                try:
                    self._indicator.set_icon_theme_path(str(icon_path.parent))
                    self._indicator.set_icon_full(icon_path.stem, APP_NAME)
                    log.info("Icon set with theme path approach")
                except Exception as e2:
                    log.error("Failed to set icon: %s", e2)
        else:
            log.warning("No icon file available for AppIndicator")

        try:
            menu = self._build_dbus_menu()
            if menu is not None:
                self._indicator.set_menu(menu)
                log.info("AppIndicator Dbusmenu set successfully")
            else:
                # Fallback: try Gio.Menu (works on some systems)
                try:
                    gio_menu = self._build_menu()
                    self._indicator.set_menu(gio_menu)
                    log.info("Using Gio.Menu fallback for AppIndicator")
                except Exception as e:
                    log.error("Failed to set any menu for AppIndicator: %s", e)
        except Exception as e:
            log.error("Failed to set AppIndicator menu: %s", e)

        log.info(
            "AppIndicator setup complete, status: %s", self._indicator.get_status()
        )

    def _generate_icon(self) -> Optional[Path]:
        """Generate a simple icon.png if the bundled one is missing or too small."""
        try:
            import struct
            import zlib

            icon_dir = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "tg-ws-proxy"
            icon_dir.mkdir(parents=True, exist_ok=True)
            icon_path = icon_dir / "tg-ws-proxy.png"

            if icon_path.exists():
                return icon_path

            size = 64
            pixels = [0] * (size * size * 4)

            bg_r, bg_g, bg_b = 0x2A, 0xAB, 0xEE
            cx, cy = size / 2, size / 2
            radius = size / 2 - 2

            for y in range(size):
                for x in range(size):
                    idx = (y * size + x) * 4
                    dx = x - cx
                    dy = y - cy
                    dist = (dx * dx + dy * dy) ** 0.5
                    if dist <= radius:
                        pixels[idx] = bg_r
                        pixels[idx + 1] = bg_g
                        pixels[idx + 2] = bg_b
                        pixels[idx + 3] = 255
                    else:
                        pixels[idx + 3] = 0

            letter_top = 14
            letter_bottom = 48
            letter_left = 20
            letter_right = 44
            bar_height = 7
            stem_width = 8
            stem_left = int(cx) - stem_width // 2
            stem_right = stem_left + stem_width

            for y in range(size):
                for x in range(size):
                    idx = (y * size + x) * 4
                    is_t = False
                    if (
                        letter_top <= y < letter_top + bar_height
                        and letter_left <= x < letter_right
                    ):
                        is_t = True
                    if (
                        letter_top + bar_height <= y < letter_bottom
                        and stem_left <= x < stem_right
                    ):
                        is_t = True
                    if is_t and pixels[idx + 3] > 0:
                        pixels[idx] = 255
                        pixels[idx + 1] = 255
                        pixels[idx + 2] = 255
                        pixels[idx + 3] = 255

            def _png_chunk(chunk_type, data):
                c = chunk_type + data
                crc = struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
                return struct.pack(">I", len(data)) + c + crc

            sig = b"\x89PNG\r\n\x1a\n"
            ihdr_data = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
            ihdr = _png_chunk(b"IHDR", ihdr_data)

            raw_rows = b""
            for y in range(size):
                raw_rows += b"\x00"
                for x in range(size):
                    idx = (y * size + x) * 4
                    raw_rows += bytes(pixels[idx : idx + 4])

            idat = _png_chunk(b"IDAT", zlib.compress(raw_rows, 9))
            iend = _png_chunk(b"IEND", b"")
            png_data = sig + ihdr + idat + iend

            icon_path.write_bytes(png_data)
            log.info(
                "Generated fallback icon at %s (%d bytes)", icon_path, len(png_data)
            )
            return icon_path
        except Exception as exc:
            log.warning("Failed to generate icon: %s", exc)
            return None

    def _build_dbus_menu(self):
        """Build a Dbusmenu.Menuitem tree for AppIndicator."""
        try:
            from gi.repository import Dbusmenu

            log.info("Dbusmenu imported successfully")
        except ImportError as e:
            log.warning("Dbusmenu not available: %s; falling back to Gio.Menu", e)
            return None

        root = Dbusmenu.Menuitem()

        host = _config.get("host", DEFAULT_CONFIG["host"])
        port = _config.get("port", DEFAULT_CONFIG["port"])
        link_host = get_link_host(host)

        items = [
            (f"Открыть в Telegram ({link_host}:{port})", "app.open-telegram"),
            ("Скопировать ссылку", "app.copy-link"),
            (None, None),
            ("Перезапустить прокси", "app.restart"),
            ("Настройки...", "app.settings"),
            ("Открыть логи", "app.open-logs"),
            (None, None),
            ("Выход", "app.quit"),
        ]

        for label, action_name in items:
            if label is None:
                item = Dbusmenu.Menuitem()
                item.property_set(Dbusmenu.MENUITEM_PROP_TYPE, "separator")
            else:
                item = Dbusmenu.Menuitem()
                item.property_set(Dbusmenu.MENUITEM_PROP_LABEL, label)
                item.connect(
                    "item-activated", lambda mi, a=action_name: self._activate_action(a)
                )
            root.child_append(item)

        return root

    def _activate_action(self, action_name: str) -> None:
        action = self.lookup_action(action_name)
        if action:
            action.activate(None)

    def _build_menu(self) -> Gio.Menu:
        menu = Gio.Menu()
        host = _config.get("host", DEFAULT_CONFIG["host"])
        port = _config.get("port", DEFAULT_CONFIG["port"])
        link_host = get_link_host(host)

        section1 = Gio.Menu()
        section1.append(f"Открыть в Telegram ({link_host}:{port})", "app.open-telegram")
        section1.append("Скопировать ссылку", "app.copy-link")
        menu.append_section(None, section1)

        section2 = Gio.Menu()
        section2.append("Перезапустить прокси", "app.restart")
        section2.append("Настройки...", "app.settings")
        section2.append("Открыть логи", "app.open-logs")
        menu.append_section(None, section2)

        section3 = Gio.Menu()
        section3.append("Выход", "app.quit")
        menu.append_section(None, section3)

        return menu

    def _refresh_menu(self) -> None:
        if self._indicator:
            menu = self._build_dbus_menu()
            if menu is not None:
                self._indicator.set_menu(menu)
            else:
                try:
                    gio_menu = self._build_menu()
                    self._indicator.set_menu(gio_menu)
                except Exception as e:
                    log.error("Failed to refresh menu: %s", e)

    def _on_open_in_telegram(self, action=None, param=None) -> None:
        url = tg_proxy_url(_config)
        log.info("Copying %s", url)
        try:
            pyperclip.copy(url)
            show_info(
                f"Ссылка скопирована в буфер обмена, отправьте её в Telegram и нажмите по ней ЛКМ:\n{url}"
            )
        except Exception as exc:
            log.error("Clipboard copy failed: %s", exc)
            show_error(f"Не удалось скопировать ссылку:\n{exc}")

    def _on_copy_link(self, action=None, param=None) -> None:
        url = tg_proxy_url(_config)
        log.info("Copying link: %s", url)
        try:
            pyperclip.copy(url)
        except Exception as exc:
            log.error("Clipboard copy failed: %s", exc)
            show_error(f"Не удалось скопировать ссылку:\n{exc}")

    def _on_restart(self, action=None, param=None) -> None:
        threading.Thread(
            target=lambda: restart_proxy(_config, show_error_from_thread), daemon=True
        ).start()

    def _on_edit_config(self, action=None, param=None) -> None:
        if self._settings_window is not None:
            self._settings_window.present()
            return

        cfg = dict(_config)

        def on_saved(merged: dict) -> None:
            _config.update(merged)
            log.info("Config saved: %s", merged)
            self._refresh_menu()

        self._settings_window = ProxySettingsWindow(
            self,
            cfg,
            DEFAULT_CONFIG,
            on_saved=on_saved,
        )
        self._settings_window.connect("close-request", self._on_settings_closed)
        self._settings_window.present()

    def _on_settings_closed(self, window) -> bool:
        self._settings_window = None
        return False

    def _on_open_logs(self, action=None, param=None) -> None:
        log.info("Opening log file: %s", LOG_FILE)
        if LOG_FILE.exists():
            env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME")
            }
            subprocess.Popen(
                ["xdg-open", str(LOG_FILE)],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
        else:
            show_info("Файл логов ещё не создан.")

    def _on_quit(self, action=None, param=None) -> None:
        global _exiting
        if _exiting:
            return
        _exiting = True
        log.info("User requested exit")
        self.quit()

    def _show_first_run(self) -> None:
        ensure_dirs()
        if FIRST_RUN_MARKER.exists():
            return

        def on_done(open_tg: bool) -> None:
            FIRST_RUN_MARKER.touch()
            if open_tg:
                self._on_open_in_telegram()

        win = FirstRunWindow(
            self,
            _config,
            DEFAULT_CONFIG,
            on_done=on_done,
        )
        win.present()


def _real_main() -> None:
    global _config

    if not acquire_lock():
        print("Приложение уже запущено.", file=sys.stderr)
        return

    _config = load_config()
    bootstrap(_config)

    app = TgWsProxyApp()
    try:
        app.run(sys.argv)
    finally:
        stop_proxy()
        release_lock()


def main() -> None:
    try:
        _real_main()
    except Exception as exc:
        error_msg = str(exc)
        tb = traceback.format_exc()
        try:
            ensure_dirs()
            LOG_FILE.write_text(f"Fatal error: {error_msg}\n{tb}\n", encoding="utf-8")
        except Exception:
            pass
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk, GLib

            def _show_fatal():
                dlg = Gtk.MessageDialog(
                    modal=True,
                    message_type=Gtk.MessageType.ERROR,
                    buttons=Gtk.ButtonsType.OK,
                    text="TG WS Proxy — Критическая ошибка",
                )
                dlg.set_property("secondary-text", error_msg)
                dlg.connect("response", lambda d, r: d.destroy())
                dlg.show()
                return GLib.SOURCE_REMOVE

            GLib.idle_add(_show_fatal)
        except Exception:
            pass


if __name__ == "__main__":
    main()
