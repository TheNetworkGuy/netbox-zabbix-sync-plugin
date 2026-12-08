"""Unit tests for the NetBox object types granted to the service account."""

import ast
import sys
from pathlib import Path
from types import ModuleType

# The plugin package imports netbox.plugins on import; stub it without
# overwriting a real module another test may have loaded.
sys.modules.setdefault("netbox", ModuleType("netbox"))
_plugins = sys.modules.setdefault("netbox.plugins", ModuleType("netbox.plugins"))
if not hasattr(_plugins, "PluginConfig"):
    _plugins.PluginConfig = type("PluginConfig", (), {})

from netbox_zabbix_sync_plugin.services.permission_requirements import REQUIREMENTS  # noqa: E402

_SERVICE_ACCOUNT = Path(__file__).parent.parent / "netbox_zabbix_sync_plugin" / "services" / "service_account.py"


def _object_types(name: str) -> set[tuple[str, str]]:
    """Parse a module-level tuple from service_account.py without importing NetBox."""
    tree = ast.parse(_SERVICE_ACCOUNT.read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return set(ast.literal_eval(node.value))
    raise AssertionError(f"{name} not found")


def _requirements_with_action(action: str) -> set[tuple[str, str]]:
    return {(req.app_label, req.model) for req in REQUIREMENTS if req.action == action}


def test_service_account_can_view_every_object_type_the_sync_may_read():
    assert _requirements_with_action("view") - _object_types("_READ_OBJECT_TYPES") == set()


def test_service_account_can_change_every_object_type_the_sync_may_write():
    assert _requirements_with_action("change") - _object_types("_WRITE_OBJECT_TYPES") == set()


def test_service_account_can_add_every_object_type_the_sync_may_create():
    assert _requirements_with_action("add") - _object_types("_JOURNAL_OBJECT_TYPES") == set()
