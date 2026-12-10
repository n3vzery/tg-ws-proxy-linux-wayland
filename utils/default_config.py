"""
Значения по умолчанию для Linux tray-приложения (GTK4/Wayland).
"""
from __future__ import annotations

import os
from typing import Any, Dict
from copy import deepcopy

_TRAY_DEFAULTS: Dict[str, Any] = {
    "port": 1443,
    "host": "127.0.0.1",
    "dc_ip": ["2:149.154.167.220", "4:149.154.167.220"],
    "verbose": False,
    "check_updates": True,
    "log_max_mb": 5,
    "buf_kb": 256,
    "pool_size": 4,
    "cfproxy": True,
    "h2": True,
    "cfproxy_user_domain_enabled": False,
    "cfproxy_user_domain": [],
    "cfproxy_worker_enabled": False,
    "cfproxy_worker_domain": [],
    "force_test_dc": False,
    "no_secure": False,
    "autostart": False,
}


def default_tray_config() -> Dict[str, Any]:
    cfg = deepcopy(_TRAY_DEFAULTS)
    cfg["secret"] = os.urandom(16).hex()
    return cfg