from __future__ import annotations

import errno
import webbrowser

from typing import Optional, Tuple, Callable

_WSA_EACCES = 10013
_WSA_EFAULT = 10014
_WSA_EADDRINUSE = 10048
_WSA_EADDRNOTAVAIL = 10049


def diagnose_listen_error(exc: BaseException) -> Tuple[Optional[str], Optional[Callable]]:
    """Map a listen-socket bind failure to a user-facing message."""
    if not isinstance(exc, OSError):
        return None, None

    err = exc.errno
    winerror = getattr(exc, "winerror", None)

    if err == errno.EADDRINUSE or winerror == _WSA_EADDRINUSE:
        return (
            "Не удалось запустить прокси:\n"
            "Порт уже используется другим приложением.\n\n"
            "Закройте приложение, использующее этот порт, "
            "или измените порт в настройках прокси и перезапустите.",
            None,
        )
    if err == errno.EACCES or winerror == _WSA_EACCES:
        return (
            "Не удалось запустить прокси:\n"
            "Недостаточно прав для прослушивания порта.",
            None,
        )
    if (
        winerror in (_WSA_EFAULT, _WSA_EADDRNOTAVAIL)
        or err in (errno.EADDRNOTAVAIL, errno.EFAULT)
    ):
        return (
            "Не удалось запустить прокси:\n"
            "Некорректный адрес для прослушивания.",
            lambda: webbrowser.open(
                "https://github.com/Flowseal/tg-ws-proxy/issues/903#issuecomment-4726752103"
            ),
        )
    return None, None