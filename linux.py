from __future__ import annotations

import locale
import multiprocessing
import os
import re
import sys
import threading
import shlex
import subprocess
import traceback
from pathlib import Path
from typing import Optional

try:
    locale.setlocale(locale.LC_ALL, "")
except locale.Error:
    os.environ.setdefault("LC_ALL", "C")

from proxy import get_link_host
from utils.update_check import relaunch_env
from utils.tray_common import (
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

_config: dict = {}
_exiting = False


def _get_sanitized_env() -> dict:
    """Restore original environment variables for child processes."""
    env = os.environ.copy()
    for var in ["LD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH"]:
        orig = var + "_ORIG"
        if orig in env:
            env[var] = env[orig]
            del env[orig]
        else:
            env.pop(var, None)
    return env


# --- Tray Process Logic ---


def tray_process_main(app_id: str, config: dict, queue: multiprocessing.Queue):
    """Entry point for the separate tray process."""
    import signal
    from PIL import Image
    import pystray
    from gi.repository import Gio, GLib

    def get_icon():
        # Check bundled icon
        icon_path = get_icon_path()
        if not icon_path.exists() or icon_path.stat().st_size < 1000:
            # Check generated fallback icon
            icon_dir = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "tg-ws-proxy"
            icon_path = icon_dir / "tg-ws-proxy.png"

        if icon_path.exists():
            try:
                return Image.open(icon_path)
            except Exception:
                pass

        # Ultimate fallback: solid blue square
        return Image.new("RGB", (64, 64), color=(42, 171, 238))

    # Communication with the main GTK4 process via DBus
    bus_path = "/" + app_id.replace(".", "/")
    proxy = Gio.DBusProxy.new_for_bus_sync(
        Gio.BusType.SESSION,
        Gio.DBusProxyFlags.NONE,
        None,
        app_id,
        bus_path,
        "org.gtk.Actions",
        None,
    )

    def activate_action(action_name: str):
        try:
            # signature: (sava{sv})
            proxy.call_sync(
                "Activate",
                GLib.Variant("(sava{sv})", (action_name, [], {})),
                Gio.DBusCallFlags.NONE,
                -1,
                None,
            )
        except Exception as e:
            print(f"Tray: Failed to activate action {action_name}: {e}")

    def build_menu(cfg: dict):
        host = cfg.get("host", DEFAULT_CONFIG["host"])
        port = cfg.get("port", DEFAULT_CONFIG["port"])
        link_host = get_link_host(host)

        return pystray.Menu(
            pystray.MenuItem(
                f"Открыть в Telegram ({link_host}:{port})",
                lambda: activate_action("open-telegram"),
            ),
            pystray.MenuItem(
                "Скопировать ссылку",
                lambda: activate_action("copy-link"),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Перезапустить прокси",
                lambda: activate_action("restart"),
            ),
            pystray.MenuItem(
                "Настройки...",
                lambda: activate_action("settings"),
            ),
            pystray.MenuItem(
                "Открыть логи",
                lambda: activate_action("open-logs"),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Выход",
                lambda: activate_action("quit"),
            ),
        )

    icon = pystray.Icon(APP_NAME, get_icon(), APP_NAME, menu=build_menu(config))

    def listen_queue():
        while True:
            try:
                item = queue.get()
                if item is None:
                    icon.stop()
                    break
                icon.menu = build_menu(item)
            except Exception:
                break

    threading.Thread(target=listen_queue, daemon=True).start()

    def on_sigterm(*args):
        icon.stop()
        sys.exit(0)

    signal.signal(signal.SIGTERM, on_sigterm)

    try:
        icon.run()
    except Exception as e:
        print(f"Tray process error: {e}")


class TrayProcess(multiprocessing.Process):
    def __init__(self, app_id: str, config: dict):
        super().__init__(name="TrayProcess", daemon=True)
        self.app_id = app_id
        self.config = config
        self.queue = multiprocessing.Queue()

    def update_config(self, config: dict):
        try:
            self.queue.put(config)
        except Exception:
            pass

    def stop(self):
        try:
            self.queue.put(None)
        except Exception:
            pass
        self.terminate()

    def run(self):
        tray_process_main(self.app_id, self.config, self.queue)


# --- Application logic (GTK4/Adwaita) ---


def get_app_class():
    import gi

    gi.require_version("Gdk", "4.0")
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, Gio, GLib
    from ui.gtk_tray_ui import (
        FirstRunWindow,
        ProxySettingsWindow,
        ask_yes_no_from_thread,
        show_error,
        show_error_from_thread,
        show_info,
        show_info_from_thread,
    )

    class TgWsProxyApp(Adw.Application):
        def __init__(self, tray_proc: Optional[TrayProcess] = None):
            super().__init__(
                application_id="com.tgwsproxy.app",
                flags=Gio.ApplicationFlags.FLAGS_NONE,
            )
            self._settings_window: Optional[ProxySettingsWindow] = None
            self._tray_proc = tray_proc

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

            self._ensure_icon_exists()
            if self._tray_proc:
                log.info("Starting tray process")
                self._tray_proc.start()

            is_first_run = not FIRST_RUN_MARKER.exists()
            log.info("Check first run: %s", is_first_run)
            self._show_first_run()

            if not self._tray_proc and not is_first_run:
                log.info("No tray, showing settings window as fallback")
                self._on_edit_config()

            check_ipv6_warning(show_info_from_thread)

        def _ensure_icon_exists(self) -> None:
            icon_path = get_icon_path()
            if not icon_path.exists() or icon_path.stat().st_size < 1000:
                self._generate_icon()

        def _generate_icon(self) -> Optional[Path]:
            """Generate a simple icon.png if the bundled one is missing or too small."""
            try:
                import struct
                import zlib

                icon_dir = (
                    Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "tg-ws-proxy"
                )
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

                letter_top, letter_bottom = 14, 48
                letter_left, letter_right = 20, 44
                bar_height, stem_width = 7, 8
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
                            pixels[idx : idx + 4] = [255, 255, 255, 255]

                def _png_chunk(chunk_type, data):
                    c = chunk_type + data
                    crc = struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
                    return struct.pack(">I", len(data)) + c + crc

                sig = b"\x89PNG\r\n\x1a\n"
                ihdr = _png_chunk(
                    b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
                )
                raw_rows = b""
                for y in range(size):
                    raw_rows += b"\x00" + bytes(
                        pixels[y * size * 4 : (y + 1) * size * 4]
                    )
                idat = _png_chunk(b"IDAT", zlib.compress(raw_rows, 9))
                iend = _png_chunk(b"IEND", b"")
                icon_path.write_bytes(sig + ihdr + idat + iend)
                log.info("Generated fallback icon at %s", icon_path)
                return icon_path
            except Exception as exc:
                log.warning("Failed to generate icon: %s", exc)
                return None

        def _on_open_in_telegram(self, action=None, param=None) -> None:
            url = tg_proxy_url(_config)
            env = _get_sanitized_env()

            log.info("Opening Telegram with URL: %s", url)

            try:
                # 1. Try Gio.AppInfo for "tg" scheme
                app_info = Gio.AppInfo.get_default_for_uri_scheme("tg")
                if app_info:
                    cmd_line = app_info.get_commandline()
                    if cmd_line:
                        try:
                            args = shlex.split(cmd_line)
                            new_args = []
                            replaced = False
                            for arg in args:
                                if "%" in arg:
                                    # Replace field codes: %u, %U, %f, %F
                                    arg = arg.replace("%u", url)
                                    arg = arg.replace("%U", url)
                                    arg = arg.replace("%f", url)
                                    arg = arg.replace("%F", url)
                                    # Strip other field codes like %i, %c, %k
                                    arg = re.sub(r"%[a-zA-Z]", "", arg)
                                    if arg.strip():
                                        new_args.append(arg)
                                        replaced = True
                                else:
                                    new_args.append(arg)

                            if not replaced:
                                new_args.append(url)

                            new_args = [a for a in new_args if a]
                            log.info("Launching Telegram handler: %s", new_args)
                            subprocess.Popen(new_args, env=env, start_new_session=True)
                            return
                        except Exception as e:
                            log.warning(
                                "Failed to launch Telegram handler via command line: %s",
                                e,
                            )

                # 2. Fallback to xdg-open
                log.info("Falling back to xdg-open")
                try:
                    subprocess.Popen(["xdg-open", url], env=env, start_new_session=True)
                    return
                except Exception as e:
                    log.warning("xdg-open failed: %s", e)

                # 3. Fallback to webbrowser.open
                import webbrowser

                if webbrowser.open(url):
                    return
            except Exception as exc:
                log.error("Unexpected error launching Telegram: %s", exc)

            # 4. Final fallback to clipboard
            log.info("Final fallback to clipboard for %s", url)
            try:
                clipboard = Gdk.Display.get_default().get_clipboard()
                clipboard.set_content(Gdk.ContentProvider.new_for_value(url))
                show_info(
                    f"Ссылка скопирована в буфер обмена, так как не удалось автоматически открыть Telegram.\n\n"
                    f"Отправьте её в Telegram (например, в «Избранное») и нажмите по ней:\n{url}"
                )
            except Exception as exc:
                log.error("Clipboard copy failed: %s", exc)
                show_error(
                    f"Не удалось открыть Telegram или скопировать ссылку:\n{exc}"
                )

        def _on_copy_link(self, action=None, param=None) -> None:
            url = tg_proxy_url(_config)
            log.info("Copying link: %s", url)
            try:
                clipboard = Gdk.Display.get_default().get_clipboard()
                clipboard.set_content(Gdk.ContentProvider.new_for_value(url))
            except Exception as exc:
                log.error("Clipboard copy failed: %s", exc)
                show_error(f"Не удалось скопировать ссылку:\n{exc}")

        def _on_restart(self, action=None, param=None) -> None:
            threading.Thread(
                target=lambda: restart_proxy(_config, show_error_from_thread),
                daemon=True,
            ).start()

        def _on_edit_config(self, action=None, param=None) -> None:
            if self._settings_window is not None:
                self._settings_window.present()
                return

            cfg = dict(_config)

            def on_saved(merged: dict) -> None:
                _config.update(merged)
                log.info("Config saved: %s", merged)
                if self._tray_proc:
                    self._tray_proc.update_config(_config)

            self._settings_window = ProxySettingsWindow(
                self, cfg, DEFAULT_CONFIG, on_saved=on_saved
            )
            self._settings_window.connect("close-request", self._on_settings_closed)
            self._settings_window.present()

        def _on_settings_closed(self, window) -> bool:
            self._settings_window = None
            return False

        def _on_open_logs(self, action=None, param=None) -> None:
            log.info("Opening log file: %s", LOG_FILE)
            if not LOG_FILE.exists():
                show_info("Файл логов ещё не создан.")
                return

            env = _get_sanitized_env()

            try:
                # Try to find a default application for text/plain (text editor)
                app_info = Gio.AppInfo.get_default_for_type("text/plain", False)

                if app_info:
                    cmd_line = app_info.get_commandline()
                    if cmd_line:
                        try:
                            args = shlex.split(cmd_line)
                            new_args = []
                            replaced = False
                            for arg in args:
                                if "%" in arg:
                                    # Replace field codes: %f, %F, %u, %U
                                    # We use the path for all of them as most editors prefer it
                                    arg = arg.replace("%f", str(LOG_FILE))
                                    arg = arg.replace("%F", str(LOG_FILE))
                                    arg = arg.replace("%u", str(LOG_FILE))
                                    arg = arg.replace("%U", str(LOG_FILE))
                                    # Strip other field codes like %i, %c, %k
                                    arg = re.sub(r"%[a-zA-Z]", "", arg)
                                    if arg.strip():
                                        new_args.append(arg)
                                        replaced = True
                                else:
                                    new_args.append(arg)

                            if not replaced:
                                new_args.append(str(LOG_FILE))

                            new_args = [a for a in new_args if a]
                            log.info("Launching text editor: %s", new_args)
                            subprocess.Popen(new_args, env=env, start_new_session=True)
                            return
                        except Exception as e:
                            log.warning(
                                "Failed to launch text editor via command line: %s", e
                            )

                # Fallback to xdg-open
                log.info("Falling back to xdg-open")
                try:
                    subprocess.Popen(
                        ["xdg-open", str(LOG_FILE)], env=env, start_new_session=True
                    )
                except Exception as e:
                    log.warning("xdg-open failed: %s", e)
                    import webbrowser

                    webbrowser.open(LOG_FILE.as_uri())
            except Exception as exc:
                log.error("Unexpected error opening logs: %s", exc)
                show_error(f"Произошла ошибка при открытии логов:\n{exc}")

        def _on_quit(self, action=None, param=None) -> None:
            global _exiting
            if _exiting:
                return
            _exiting = True
            log.info("User requested exit")
            if self._tray_proc:
                self._tray_proc.stop()
            self.quit()

        def _show_first_run(self) -> None:
            ensure_dirs()
            if FIRST_RUN_MARKER.exists():
                return

            def on_done(open_tg: bool) -> None:
                FIRST_RUN_MARKER.touch()
                if open_tg:
                    self._on_open_in_telegram()

            win = FirstRunWindow(self, _config, DEFAULT_CONFIG, on_done=on_done)
            win.present()

    return TgWsProxyApp


def _show_error(msg: str) -> None:
    # Module-level error reporting used before the GTK app is up (for
    # example by _restart_after_update). The running app reports errors
    # through show_error_from_thread instead.
    log.error("%s", msg)


def _restart_after_update() -> None:
    # Relaunch the freshly installed binary with the same arguments after
    # an in-place update, mirroring upstream. On launch failure the running
    # proxy is recovered instead of exiting.
    from utils.linux_update import exe_path

    stop_proxy()
    release_lock()
    exe = str(exe_path())
    try:
        subprocess.Popen(
            [exe, *sys.argv[1:]], env=relaunch_env(),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, start_new_session=True,
        )
    except OSError as exc:
        log.error("Failed to launch updated binary: %s", exc)
        if acquire_lock():
            start_proxy(_config, _show_error)
        _show_error(f"Не удалось запустить обновлённый бинарник: {exc}")
        return
    os._exit(0)


def _real_main() -> None:
    global _config

    if not acquire_lock():
        print("Приложение уже запущено.", file=sys.stderr)
        return

    _config = load_config()
    bootstrap(_config)

    tray_proc = None
    if sys.platform == "linux":
        tray_proc = TrayProcess("com.tgwsproxy.app", _config)

    AppClass = get_app_class()
    app = AppClass(tray_proc=tray_proc)
    try:
        app.run(sys.argv)
    finally:
        if tray_proc:
            tray_proc.stop()
        stop_proxy()
        release_lock()


def main() -> None:
    multiprocessing.freeze_support()
    if sys.platform == "linux":
        try:
            multiprocessing.set_start_method("spawn")
        except RuntimeError:
            pass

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
                    text="TG WS Proxy - Критическая ошибка",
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
