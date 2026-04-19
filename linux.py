from __future__ import annotations

import locale
import gettext
import os
import subprocess
import sys
import threading
import traceback
from typing import Optional

try:
    locale.setlocale(locale.LC_ALL, '')
except locale.Error:
    pass

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('AyatanaAppIndicator3', '0.1')
from gi.repository import Adw, Gio  # noqa: E402

import pyperclip  # noqa: E402

from proxy import get_link_host  # noqa: E402

from utils.tray_common import (  # noqa: E402
    APP_NAME, DEFAULT_CONFIG, FIRST_RUN_MARKER, LOG_FILE,
    acquire_lock, bootstrap, check_ipv6_warning,
    ensure_dirs, get_icon_path, load_config, log,
    maybe_notify_update, release_lock, restart_proxy,
    start_proxy, stop_proxy, tg_proxy_url,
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

        start_proxy(_config, show_error_from_thread)
        maybe_notify_update(_config, lambda: _exiting, ask_yes_no_from_thread)
        self._setup_indicator()
        self._show_first_run()
        check_ipv6_warning(show_info_from_thread)

    def _setup_indicator(self) -> None:
        try:
            from gi.repository import AyatanaAppIndicator3 as AppIndicator
        except ImportError:
            log.warning("AyatanaAppIndicator3 not available; tray icon disabled")
            return

        self._indicator = AppIndicator.Indicator.new(
            APP_NAME,
            APP_NAME.lower(),
            AppIndicator.IndicatorCategory.APPLICATION_STATUS,
        )
        self._indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
        icon_path = get_icon_path()
        if icon_path.exists():
            self._indicator.set_icon_theme_path(str(icon_path.parent))
            self._indicator.set_icon_full(str(icon_path.stem), APP_NAME)
        self._indicator.set_menu(self._build_menu())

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
            self._indicator.set_menu(self._build_menu())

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
            self, cfg, DEFAULT_CONFIG, on_saved=on_saved,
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
                k: v for k, v in os.environ.items()
                if k not in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME")
            }
            subprocess.Popen(
                ["xdg-open", str(LOG_FILE)], env=env,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL, start_new_session=True,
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
            self, _config, DEFAULT_CONFIG, on_done=on_done,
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
        tb = traceback.format_exc()
        try:
            ensure_dirs()
            LOG_FILE.write_text(f"Fatal error: {exc}\n{tb}\n", encoding="utf-8")
        except Exception:
            pass
        try:
            import gi
            gi.require_version('Gtk', '4.0')
            from gi.repository import Gtk, GLib

            def _show_fatal():
                dlg = Gtk.MessageDialog(
                    modal=True,
                    message_type=Gtk.MessageType.ERROR,
                    buttons=Gtk.ButtonsType.OK,
                    text="TG WS Proxy — Критическая ошибка",
                )
                dlg.set_property("secondary-text", str(exc))
                dlg.connect("response", lambda d, r: d.destroy())
                dlg.show()
                return GLib.SOURCE_REMOVE

            GLib.idle_add(_show_fatal)
        except Exception:
            pass


if __name__ == "__main__":
    main()
