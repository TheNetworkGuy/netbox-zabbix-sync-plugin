"""Plugin diagnostics from LocalBackend must land in the sync log output."""

import logging
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

for mod_name in ("netbox", "netbox.plugins", "netbox.models"):
    if mod_name not in sys.modules:
        sys.modules[mod_name] = ModuleType(mod_name)

sys.modules["netbox.plugins"].PluginConfig = type("PluginConfig", (), {})  # type: ignore[attr-defined]
sys.modules["netbox.models"].NetBoxModel = type("NetBoxModel", (), {})  # type: ignore[attr-defined]

from netbox_zabbix_sync_plugin.services.local_backend import LocalBackend  # noqa: E402

LINES: list[str] = []


class RecordingHandler(logging.Handler):
    """Stands in for SyncLogDBHandler and keeps the messages in memory."""

    def __init__(self, sync_log_id):
        super().__init__()

    def emit(self, record):
        LINES.append(record.getMessage())


def run_sync(sync):
    ctx = {
        "config": {},
        "nb_host": "http://netbox",
        "nb_token": "token",
        "zbx_host": "http://zabbix",
        "zbx_user": "",
        "zbx_pass": "",
        "zbx_token": "",
        "device_filter": None,
        "vm_filter": None,
        "log_level": logging.DEBUG,
        "sync_log_pk": 1,
        "runner_name": "Local Runner",
    }
    stubs = {
        "django.utils.timezone": SimpleNamespace(now=lambda: None),
        "netbox_zabbix_sync": SimpleNamespace(Sync=MagicMock(return_value=sync)),
        "pynetbox": ModuleType("pynetbox"),
        "pynetbox.core": ModuleType("pynetbox.core"),
        "pynetbox.core.query": SimpleNamespace(RequestError=type("RequestError", (Exception,), {})),
        "netbox_zabbix_sync_plugin.models": ModuleType("netbox_zabbix_sync_plugin.models"),
        "netbox_zabbix_sync_plugin.models.sync_log": SimpleNamespace(
            SyncLog=MagicMock(), SyncLogStatus=SimpleNamespace(FAILED="failed", COMPLETED="completed")
        ),
        "netbox_zabbix_sync_plugin.services.sync_log_handler": SimpleNamespace(SyncLogDBHandler=RecordingHandler),
    }
    LINES.clear()
    with patch.dict(sys.modules, stubs):
        LocalBackend._execute_sync(ctx)


def test_connect_failure_reaches_sync_log():
    sync = MagicMock()
    sync.connect.return_value = False

    run_sync(sync)

    assert any("connect() returned False" in line for line in LINES)


def test_unexpected_exception_reaches_sync_log():
    sync = MagicMock()
    sync.connect.return_value = True
    sync.start.side_effect = RuntimeError("zabbix is down")

    run_sync(sync)

    assert any("Sync failed with exception" in line for line in LINES)


def test_handler_is_detached_afterwards():
    sync = MagicMock()
    sync.connect.return_value = False
    plugin_logger = logging.getLogger("netbox_zabbix_sync_plugin.services.local_backend")

    run_sync(sync)

    assert not any(isinstance(h, RecordingHandler) for h in plugin_logger.handlers)
