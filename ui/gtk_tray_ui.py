from __future__ import annotations

import os
import socket as _socket
import threading
import webbrowser
from typing import Any, Callable, Dict, Optional, Tuple, Union

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from proxy import __version__, coerce_domain_list, get_link_host, parse_dc_ip_list  # noqa: E402
from proxy.balancer import balancer  # noqa: E402
from utils.update_check import RELEASES_PAGE_URL, get_status  # noqa: E402


_CFPROXY_HELP_URL = (
    "https://github.com/n3vzery/tg-ws-proxy-linux-wayland/blob/main/docs/CfProxy.md"
)
_CFWORKER_HELP_URL = (
    "https://github.com/n3vzery/tg-ws-proxy-linux-wayland/blob/main/docs/CfProxy.md"
)
_CFPROXY_TEST_DCS = [1, 2, 3, 4, 5, 203]
_CFWORKER_TEST_DST = {
    1: "149.154.175.50",
    2: "149.154.167.51",
    3: "149.154.175.100",
    4: "149.154.167.91",
    5: "149.154.171.5",
    203: "91.105.192.100",
}


# ---------------------------------------------------------------------------
# CF proxy connectivity tests (pure Python, no UI dependency)
# ---------------------------------------------------------------------------


def _run_connectivity_test(cases: list) -> dict:
    import base64
    import ssl

    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    results = {}
    for dc, connect_host, sni_host, req_host, path in cases:
        try:
            with _socket.create_connection((connect_host, 443), timeout=5) as raw:
                with ctx.wrap_socket(raw, server_hostname=sni_host) as ssock:
                    ws_key = base64.b64encode(os.urandom(16)).decode()
                    req = (
                        f"GET {path} HTTP/1.1\r\n"
                        f"Host: {req_host}\r\n"
                        f"Upgrade: websocket\r\n"
                        f"Connection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {ws_key}\r\n"
                        f"Sec-WebSocket-Version: 13\r\n"
                        f"Sec-WebSocket-Protocol: binary\r\n"
                        f"\r\n"
                    ).encode()
                    ssock.sendall(req)
                    ssock.settimeout(5)
                    buf = b""
                    while b"\r\n\r\n" not in buf:
                        chunk = ssock.recv(512)
                        if not chunk:
                            break
                        buf += chunk
                    first = buf.decode("utf-8", errors="replace").split("\r\n")[0]
                    if "101" in first:
                        results[dc] = True
                    else:
                        results[dc] = first or "нет ответа"
                    ssock.close()
                raw.close()
        except _socket.timeout:
            results[dc] = "таймаут"
        except OSError as exc:
            msg = str(exc)
            results[dc] = msg[:60] if len(msg) > 60 else msg
    return results


def _run_cfproxy_connectivity_test(domain: str) -> dict:
    cases = []
    for dc in _CFPROXY_TEST_DCS:
        host = f"kws{dc}.{domain}"
        cases.append((dc, host, host, host, "/apiws"))
    return _run_connectivity_test(cases)


def _run_cfworker_connectivity_test(domain: str) -> dict:
    cases = []
    for dc in _CFPROXY_TEST_DCS:
        dst = _CFWORKER_TEST_DST[dc]
        path = f"/apiws?dst={dst}&dc={dc}&media=0"
        cases.append((dc, domain, domain, domain, path))
    return _run_connectivity_test(cases)


def _run_cfproxy_multi_test(domains: list) -> dict:
    return {domain: _run_cfproxy_connectivity_test(domain) for domain in domains}


def _run_cfworker_multi_test(domains: list) -> dict:
    return {domain: _run_cfworker_connectivity_test(domain) for domain in domains}


def _run_cfproxy_auto_test(domains: list) -> tuple:
    merged: dict = {}
    best_domain = None
    for domain in reversed(domains):
        res = _run_cfproxy_connectivity_test(domain)
        if all(v is True for v in res.values()):
            return domain, res
        for dc, v in res.items():
            if v is True:
                merged[dc] = True
                best_domain = domain
            elif dc not in merged:
                merged[dc] = v
    return best_domain, merged


def _format_cfproxy_test_results(domain: str, results: dict) -> Tuple[str, str]:
    ok = [dc for dc, v in results.items() if v is True]
    fail = [(dc, v) for dc, v in results.items() if v is not True]
    if len(ok) == len(_CFPROXY_TEST_DCS):
        title = "CF-прокси: всё работает"
        msg = f"\u2713 Все {len(_CFPROXY_TEST_DCS)} серверов доступны через {domain}."
    elif not ok:
        title = "CF-прокси: недоступен"
        msg = f"\u2717 Ни один сервер не отвечает через {domain}.\n\nОшибки:\n"
        msg += "\n".join(f"  kws{dc}: {v}" for dc, v in fail)
    else:
        title = "CF-прокси: частично работает"
        msg = (
            f"Домен: {domain}\n\n"
            f"\u2713 Работают: {', '.join(f'kws{dc}' for dc in ok)}\n\n"
            f"\u2717 Недоступны:\n" + "\n".join(f"  kws{dc}: {v}" for dc, v in fail)
        )
    return title, msg


def _format_cfproxy_auto_test_results(ok_domain, results: dict) -> Tuple[str, str]:
    if ok_domain is not None:
        title = "CF-прокси: доступен"
        ok = [dc for dc, v in results.items() if v is True]
        msg = f"\u2713 CF-прокси работает. {len(ok)} из {len(_CFPROXY_TEST_DCS)} серверов доступны."
    else:
        title = "CF-прокси: недоступен"
        msg = "\u2717 Ни один из автоматических CF-доменов не отвечает.\n"
        msg += "Возможно, блокировка или проблемы с сетью."
    return title, msg


def _format_multi_connectivity_results(
    title: str, per_domain: dict, label_prefix: str = "DC"
) -> Tuple[str, str]:
    lines = []
    for domain, results in per_domain.items():
        ok = [dc for dc, v in results.items() if v is True]
        fail = [(dc, v) for dc, v in results.items() if v is not True]
        if len(ok) == len(_CFPROXY_TEST_DCS):
            lines.append(f"\u2713 {domain}: все серверы доступны")
        elif not ok:
            lines.append(f"\u2717 {domain}: недоступен")
            for dc, v in fail:
                lines.append(f"    {label_prefix}{dc}: {v}")
        else:
            lines.append(
                f"~ {domain}: {len(ok)}/{len(_CFPROXY_TEST_DCS)} "
                f"({', '.join(f'{label_prefix}{dc}' for dc in ok)})"
            )
    return title, "\n".join(lines)


# ---------------------------------------------------------------------------
# Dialog helpers (must be called from the GTK main thread)
# ---------------------------------------------------------------------------


def show_error(text: str, title: str = "TG WS Proxy - Ошибка") -> None:
    parent = _get_active_window()
    dialog = Gtk.MessageDialog(
        transient_for=parent,
        modal=True,
        message_type=Gtk.MessageType.ERROR,
        buttons=Gtk.ButtonsType.OK,
        text=title,
    )
    dialog.set_property("secondary-text", text)
    dialog.connect("response", lambda d, r: d.destroy())
    dialog.show()


def show_info(text: str, title: str = "TG WS Proxy") -> None:
    parent = _get_active_window()
    dialog = Gtk.MessageDialog(
        transient_for=parent,
        modal=True,
        message_type=Gtk.MessageType.INFO,
        buttons=Gtk.ButtonsType.OK,
        text=title,
    )
    dialog.set_property("secondary-text", text)
    dialog.connect("response", lambda d, r: d.destroy())
    dialog.show()


def ask_yes_no(text: str, title: str = "TG WS Proxy") -> bool:
    parent = _get_active_window()
    dialog = Gtk.MessageDialog(
        transient_for=parent,
        modal=True,
        message_type=Gtk.MessageType.QUESTION,
        buttons=Gtk.ButtonsType.YES_NO,
        text=title,
    )
    dialog.set_property("secondary-text", text)
    response = dialog.run()
    dialog.destroy()
    return response == Gtk.ResponseType.YES


def _get_active_window() -> Optional[Gtk.Window]:
    app = Adw.Application.get_default()
    if app is not None:
        return app.get_active_window()
    return None


# ---------------------------------------------------------------------------
# Thread-safe dialog helpers (can be called from any thread)
# ---------------------------------------------------------------------------


def show_error_from_thread(text: str, title: str = "TG WS Proxy - Ошибка") -> None:
    GLib.idle_add(show_error, text, title)


def show_info_from_thread(text: str, title: str = "TG WS Proxy") -> None:
    GLib.idle_add(show_info, text, title)


def ask_yes_no_from_thread(text: str, title: str = "TG WS Proxy") -> bool:
    result = [False]
    done = threading.Event()

    def _do():
        result[0] = ask_yes_no(text, title)
        done.set()
        return GLib.SOURCE_REMOVE

    GLib.idle_add(_do)
    done.wait()
    return result[0]


# ---------------------------------------------------------------------------
# Settings window
# ---------------------------------------------------------------------------


class ProxySettingsWindow(Adw.ApplicationWindow):
    def __init__(
        self,
        app: Adw.Application,
        cfg: dict,
        default_config: dict,
        on_saved: Optional[Callable[[dict], None]] = None,
        **kwargs,
    ):
        super().__init__(application=app, **kwargs)
        self._cfg = cfg
        self._default_config = default_config
        self._on_saved = on_saved
        self.set_title("TG WS Proxy - Настройки")
        self.set_default_size(480, 640)
        self.set_modal(True)

        self._build_ui()

    def _build_ui(self) -> None:
        cfg = self._cfg
        dc = self._default_config

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_content(main_box)

        header = Adw.HeaderBar()
        header.add_css_class("flat")
        main_box.append(header)

        save_btn = Gtk.Button(label="Сохранить")
        save_btn.add_css_class("suggested-action")
        save_btn.connect("clicked", self._on_save)
        header.pack_end(save_btn)

        cancel_btn = Gtk.Button(label="Отмена")
        cancel_btn.connect("clicked", lambda *_: self.close())
        header.pack_start(cancel_btn)

        page = Adw.PreferencesPage()
        page.set_vexpand(True)
        main_box.append(page)

        # --- Header group with version ---
        header_group = Adw.PreferencesGroup()
        header_group.set_title("Настройки")
        header_group.set_description(f"Версия {__version__}")
        page.add(header_group)

        donate_row = Adw.ActionRow(title="Поддержать проект")
        donate_btn = Gtk.Button(label="Donate ♥")
        donate_btn.add_css_class("suggested-action")
        donate_btn.add_css_class("pill")
        donate_btn.set_valign(Gtk.Align.CENTER)
        donate_btn.connect(
            "clicked",
            lambda *_: webbrowser.open(
                "https://github.com/n3vzery/tg-ws-proxy-linux-wayland/blob/main/docs/Funding.md"
            ),
        )
        donate_row.add_suffix(donate_btn)
        header_group.add(donate_row)

        # --- Connection ---
        conn_group = Adw.PreferencesGroup()
        conn_group.set_title("Подключение MTProto")
        page.add(conn_group)

        self._host_row = Adw.EntryRow(title="IP-адрес")
        self._host_row.set_text(str(cfg.get("host", dc["host"])))
        self._host_row.set_tooltip_text(
            "Адрес, на котором прокси принимает подключения.\n"
            "Обычно 127.0.0.1 - локальная сеть, 0.0.0.0 - все интерфейсы"
        )
        conn_group.add(self._host_row)

        self._port_row = Adw.SpinRow.new_with_range(1, 65535, 1)
        self._port_row.set_title("Порт")
        self._port_row.set_value(int(cfg.get("port", dc["port"])))
        self._port_row.set_tooltip_text(
            "Порт прокси. В Telegram Desktop в настройках прокси должен быть "
            "указан тот же порт"
        )
        conn_group.add(self._port_row)

        secret_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

        self._secret_row = Adw.EntryRow(title="Secret")
        self._secret_row.set_text(str(cfg.get("secret", dc["secret"])))
        self._secret_row.set_tooltip_text("Секретный ключ для авторизации клиентов")
        secret_box.append(self._secret_row)

        regen_btn = Gtk.Button()
        regen_btn.set_icon_name("view-refresh-symbolic")
        regen_btn.set_tooltip_text("Сгенерировать новый секрет")
        regen_btn.set_valign(Gtk.Align.CENTER)
        regen_btn.connect("clicked", self._on_regen_secret)
        secret_box.append(regen_btn)

        secret_row_wrapper = Adw.ActionRow(title="Secret")
        secret_row_wrapper.add_suffix(secret_box)
        conn_group.add(secret_row_wrapper)

        # --- DC → IP ---
        dc_group = Adw.PreferencesGroup()
        dc_group.set_title("Датацентры Telegram (DC → IP)")
        dc_group.set_description("По одному правилу на строку, формат: номер:IP")
        page.add(dc_group)

        dc_text = "\n".join(cfg.get("dc_ip", dc["dc_ip"]))
        self._dc_buffer = Gtk.TextBuffer()
        self._dc_buffer.set_text(dc_text)

        dc_scroll = Gtk.ScrolledWindow()
        dc_scroll.set_min_content_height(120)
        dc_scroll.set_vexpand(False)
        dc_view = Gtk.TextView.new_with_buffer(self._dc_buffer)
        dc_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        dc_view.set_tooltip_text(
            "Соответствие номера датацентра Telegram (DC) и IP-адреса сервера.\n"
            "Каждая строка: «номер:IP», например 4:149.154.167.220.\n\n"
            "Если у вас не работают медиа и работает CF-прокси, "
            "попробуйте убрать строку 2:149.154.167.220"
        )
        dc_scroll.set_child(dc_view)

        dc_row = Adw.ActionRow()
        dc_row.set_child(dc_scroll)
        dc_group.add(dc_row)

        # --- CF Proxy ---
        cf_group = Adw.PreferencesGroup()
        cf_group.set_title("Cloudflare Proxy")
        page.add(cf_group)

        self._cfproxy_row = Adw.SwitchRow(title="Включить CF-прокси")
        self._cfproxy_row.set_active(bool(cfg.get("cfproxy", dc.get("cfproxy", True))))
        self._cfproxy_row.set_tooltip_text(
            "Использовать Cloudflare прокси для недоступных датацентров"
        )
        cf_group.add(self._cfproxy_row)

        self._cf_test_btn = Gtk.Button(label="Тест")
        self._cf_test_btn.set_valign(Gtk.Align.CENTER)
        self._cf_test_btn.connect("clicked", self._on_cf_test)

        cf_test_row = Adw.ActionRow(title="Проверить доступность")
        cf_test_row.add_suffix(self._cf_test_btn)
        cf_group.add(cf_test_row)

        self._cf_domain_row = Adw.EntryRow(title="Свои CF-домены")
        saved_domains = ", ".join(
            coerce_domain_list(cfg.get("cfproxy_user_domain", dc.get("cfproxy_user_domain", [])))
        )
        self._cf_domain_row.set_text(saved_domains)
        self._cf_domain_row.set_tooltip_text(
            "Ваши домены, проксируемые через Cloudflare, для WS-подключения.\n"
            "Несколько доменов через запятую. Если не указаны - "
            "выбираются автоматически из поддерживаемых доменов"
        )
        cf_group.add(self._cf_domain_row)

        help_row = Adw.ActionRow(title="Документация CfProxy")
        help_btn = Gtk.Button(label="?")
        help_btn.set_valign(Gtk.Align.CENTER)
        help_btn.connect("clicked", lambda *_: webbrowser.open(_CFPROXY_HELP_URL))
        help_row.add_suffix(help_btn)
        cf_group.add(help_row)

        cf_worker_group = Adw.PreferencesGroup()
        cf_worker_group.set_title("Cloudflare Worker")
        page.add(cf_worker_group)

        self._cf_worker_domain_row = Adw.EntryRow(title="CF Worker домены")
        saved_worker_domains = ", ".join(
            coerce_domain_list(
                cfg.get("cfproxy_worker_domain", dc.get("cfproxy_worker_domain", []))
            )
        )
        self._cf_worker_domain_row.set_text(saved_worker_domains)
        self._cf_worker_domain_row.set_tooltip_text(
            "Домены Cloudflare Worker для обхода блокировок.\n"
            "Несколько доменов через запятую"
        )
        cf_worker_group.add(self._cf_worker_domain_row)

        self._cf_worker_test_btn = Gtk.Button(label="Тест")
        self._cf_worker_test_btn.set_valign(Gtk.Align.CENTER)
        self._cf_worker_test_btn.connect("clicked", self._on_cf_worker_test)
        cf_worker_test_row = Adw.ActionRow(title="Проверить CF Worker")
        cf_worker_test_row.add_suffix(self._cf_worker_test_btn)
        cf_worker_group.add(cf_worker_test_row)

        worker_help_row = Adw.ActionRow(title="Документация CfWorker")
        worker_help_btn = Gtk.Button(label="?")
        worker_help_btn.set_valign(Gtk.Align.CENTER)
        worker_help_btn.connect("clicked", lambda *_: webbrowser.open(_CFWORKER_HELP_URL))
        worker_help_row.add_suffix(worker_help_btn)
        cf_worker_group.add(worker_help_row)

        # --- Logging & Performance ---
        log_group = Adw.PreferencesGroup()
        log_group.set_title("Логи и производительность")
        page.add(log_group)

        self._verbose_row = Adw.SwitchRow(title="Подробное логирование (verbose)")
        self._verbose_row.set_active(bool(cfg.get("verbose", False)))
        self._verbose_row.set_tooltip_text(
            "Если включено, в файл логов пишется больше подробностей - "
            "необходимо при поиске неполадок"
        )
        log_group.add(self._verbose_row)

        self._buf_row = Adw.SpinRow.new_with_range(4, 4096, 64)
        self._buf_row.set_title("Буфер, КБ")
        self._buf_row.set_value(int(cfg.get("buf_kb", dc["buf_kb"])))
        self._buf_row.set_tooltip_text(
            "Размер буфера приёма/передачи в килобайтах.\n"
            "Больше значение - больше выделение памяти на сокет"
        )
        log_group.add(self._buf_row)

        self._pool_row = Adw.SpinRow.new_with_range(0, 32, 1)
        self._pool_row.set_title("Пул WebSocket-сессий")
        self._pool_row.set_value(int(cfg.get("pool_size", dc["pool_size"])))
        self._pool_row.set_tooltip_text(
            "Сколько параллельных WebSocket-сессий к одному датацентру можно держать.\n"
            "Увеличение может помочь при высокой нагрузке"
        )
        log_group.add(self._pool_row)

        self._log_mb_row = Adw.SpinRow.new_with_range(1, 100, 1)
        self._log_mb_row.set_title("Макс. размер лога, МБ")
        self._log_mb_row.set_value(float(cfg.get("log_max_mb", dc["log_max_mb"])))
        self._log_mb_row.set_tooltip_text(
            "Максимальный размер файла лога; при достижении лимита файл перезаписывается"
        )
        log_group.add(self._log_mb_row)

        # --- Updates ---
        upd_group = Adw.PreferencesGroup()
        upd_group.set_title("Обновления")
        page.add(upd_group)

        self._check_updates_row = Adw.SwitchRow(
            title="Проверять обновления при запуске"
        )
        self._check_updates_row.set_active(
            bool(cfg.get("check_updates", dc.get("check_updates", True)))
        )
        self._check_updates_row.set_tooltip_text(
            "При запуске проверять наличие обновлений"
        )
        upd_group.add(self._check_updates_row)

        st = get_status()
        if st.get("error"):
            upd_status = "Не удалось связаться с GitHub. Проверьте сеть."
        elif not st.get("checked"):
            upd_status = "Статус появится после фоновой проверки при запуске."
        elif st.get("has_update") and st.get("latest"):
            upd_status = (
                f"На GitHub доступна версия {st['latest']} (у вас {__version__})."
            )
        elif st.get("ahead_of_release") and st.get("latest"):
            upd_status = (
                f"У вас {__version__} - новее последнего релиза на GitHub "
                f"({st['latest']})."
            )
        else:
            upd_status = "Установлена последняя известная версия с GitHub."

        upd_status_row = Adw.ActionRow(title=upd_status)
        upd_status_row.set_subtitle_selectable(True)
        rel_url = (st.get("html_url") or "").strip() or RELEASES_PAGE_URL
        release_btn = Gtk.Button(label="Страница релиза")
        release_btn.set_valign(Gtk.Align.CENTER)
        release_btn.connect("clicked", lambda *_: webbrowser.open(rel_url))
        upd_status_row.add_suffix(release_btn)
        upd_group.add(upd_status_row)

        # --- Autostart ---
        auto_group = Adw.PreferencesGroup()
        auto_group.set_title("Автозапуск")
        page.add(auto_group)

        self._autostart_row = Adw.SwitchRow(title="Автозапуск при входе в систему")
        self._autostart_row.set_tooltip_text(
            "Запускать TG WS Proxy при входе в систему через XDG autostart"
        )
        from utils.tray_common import is_autostart_enabled

        self._autostart_row.set_active(is_autostart_enabled())
        auto_group.add(self._autostart_row)

    def _on_regen_secret(self, _btn=None) -> None:
        self._secret_row.set_text(os.urandom(16).hex())

    def _on_cf_test(self, _btn=None) -> None:
        domains = coerce_domain_list(self._cf_domain_row.get_text())
        btn = self._cf_test_btn
        btn.set_sensitive(False)
        btn.set_label("...")

        if domains:

            def _worker():
                per = _run_cfproxy_multi_test(domains)
                GLib.idle_add(self._on_cf_multi_test_done, btn, "CF-прокси", per, "kws")

            threading.Thread(target=_worker, daemon=True).start()
        else:

            def _worker_auto():
                ok_domain, res = _run_cfproxy_auto_test(balancer.domains)
                GLib.idle_add(self._on_cf_test_done, btn, ok_domain, res, True, res)

            threading.Thread(target=_worker_auto, daemon=True).start()

    def _on_cf_worker_test(self, _btn=None) -> None:
        domains = coerce_domain_list(self._cf_worker_domain_row.get_text())
        if not domains:
            show_error("Укажите хотя бы один CF Worker домен.")
            return
        btn = self._cf_worker_test_btn
        btn.set_sensitive(False)
        btn.set_label("...")

        def _worker():
            per = _run_cfworker_multi_test(domains)
            GLib.idle_add(
                self._on_cf_multi_test_done, btn, "CF Worker", per, "DC"
            )

        threading.Thread(target=_worker, daemon=True).start()

    def _on_cf_test_done(self, btn, domain, results, is_auto, *args) -> None:
        btn.set_sensitive(True)
        btn.set_label("Тест")
        if is_auto:
            title, msg = _format_cfproxy_auto_test_results(domain, results)
        else:
            title, msg = _format_cfproxy_test_results(domain, results)
        show_info(msg, title)

    def _on_cf_multi_test_done(self, btn, title, per_domain, label_prefix) -> None:
        btn.set_sensitive(True)
        btn.set_label("Тест")
        title, msg = _format_multi_connectivity_results(title, per_domain, label_prefix)
        show_info(msg, title)

    def _on_save(self, _btn=None) -> None:
        merged = self._validate()
        if isinstance(merged, str):
            show_error(merged)
            return

        from utils.tray_common import save_config, set_autostart_enabled

        save_config(merged)
        set_autostart_enabled(bool(merged.get("autostart", False)))

        if self._on_saved:
            self._on_saved(merged)

        if ask_yes_no(
            "Настройки сохранены.\n\nПерезапустить прокси сейчас?", "Перезапустить?"
        ):
            import threading
            from utils.tray_common import restart_proxy

            threading.Thread(
                target=lambda: restart_proxy(merged, show_error_from_thread),
                daemon=True,
            ).start()

        self.close()

    def _validate(self) -> Union[dict, str]:
        host_val = self._host_row.get_text().strip()
        try:
            _socket.inet_aton(host_val)
        except OSError:
            return "Некорректный IP-адрес."

        port_val = int(self._port_row.get_value())

        start = self._dc_buffer.get_start_iter()
        end = self._dc_buffer.get_end_iter()
        dc_text = self._dc_buffer.get_text(start, end, False)
        lines = [line.strip() for line in dc_text.strip().splitlines() if line.strip()]
        try:
            parse_dc_ip_list(lines)
        except ValueError as e:
            return str(e)

        secret_val = self._secret_row.get_text().strip()
        if len(secret_val) != 32:
            return "Secret должен содержать ровно 32 hex-символа (16 байт)."
        try:
            bytes.fromhex(secret_val)
        except ValueError:
            return "Secret должен состоять только из hex-символов (0-9, a-f)."

        new_cfg: Dict[str, Any] = {
            "host": host_val,
            "port": port_val,
            "secret": secret_val,
            "dc_ip": lines,
            "verbose": self._verbose_row.get_active(),
            "buf_kb": int(self._buf_row.get_value()),
            "pool_size": int(self._pool_row.get_value()),
            "log_max_mb": float(self._log_mb_row.get_value()),
            "check_updates": self._check_updates_row.get_active(),
            "cfproxy": self._cfproxy_row.get_active(),
            "cfproxy_user_domain": coerce_domain_list(self._cf_domain_row.get_text()),
            "cfproxy_worker_domain": coerce_domain_list(
                self._cf_worker_domain_row.get_text()
            ),
            "autostart": self._autostart_row.get_active(),
        }
        return new_cfg


# ---------------------------------------------------------------------------
# First-run window
# ---------------------------------------------------------------------------


class FirstRunWindow(Adw.ApplicationWindow):
    def __init__(
        self,
        app: Adw.Application,
        cfg: dict,
        default_config: dict,
        on_done: Optional[Callable[[bool], None]] = None,
        **kwargs,
    ):
        super().__init__(application=app, **kwargs)
        self._on_done = on_done
        self.set_title("TG WS Proxy")
        self.set_default_size(520, 480)
        self.set_modal(True)

        self._build_ui(cfg, default_config)

    def _build_ui(self, cfg: dict, default_config: dict) -> None:
        host = cfg.get("host", default_config["host"])
        port = cfg.get("port", default_config["port"])
        secret = cfg.get("secret", default_config["secret"])
        link_host = get_link_host(host)
        tg_url = f"tg://proxy?server={link_host}&port={port}&secret=dd{secret}"

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        main_box.set_margin_start(24)
        main_box.set_margin_end(24)
        main_box.set_margin_top(12)
        main_box.set_margin_bottom(24)
        self.set_content(main_box)

        header = Adw.HeaderBar()
        header.add_css_class("flat")
        main_box.append(header)

        title_label = Gtk.Label()
        title_label.set_markup("<b>Прокси запущен и работает в системном трее</b>")
        title_label.set_xalign(0)
        main_box.append(title_label)

        info_text = (
            "Как подключить Telegram Desktop:\n\n"
            "<b>Автоматически:</b>\n"
            "  ПКМ по иконке в трее → «Открыть в Telegram»\n"
            f"  Или ссылка: {tg_url}\n\n"
            "<b>Вручную:</b>\n"
            "  Настройки → Продвинутые → Тип подключения → Прокси\n"
            f"  MTProto → {link_host} : {port}\n"
            f"  Secret: dd{secret}"
        )
        info_label = Gtk.Label()
        info_label.set_markup(info_text)
        info_label.set_xalign(0)
        info_label.set_wrap(True)
        info_label.set_selectable(True)
        main_box.append(info_label)

        main_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        self._open_tg_check = Gtk.CheckButton(label="Открыть прокси в Telegram сейчас")
        self._open_tg_check.set_active(True)
        main_box.append(self._open_tg_check)

        start_btn = Gtk.Button(label="Начать")
        start_btn.add_css_class("suggested-action")
        start_btn.add_css_class("pill")
        start_btn.set_halign(Gtk.Align.CENTER)
        start_btn.connect("clicked", self._on_start)
        main_box.append(start_btn)

    def _on_start(self, _btn=None) -> None:
        open_tg = self._open_tg_check.get_active()
        if self._on_done:
            self._on_done(open_tg)
        self.close()
