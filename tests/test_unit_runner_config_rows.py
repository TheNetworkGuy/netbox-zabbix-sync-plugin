"""
Unit tests for creating a local runner's ConnectConfig/SyncConfig rows on save (#39).

The rows used to be created as a side effect of opening the runner's detail page
(a GET request). They are now created by a post_save signal on the runner, and
migration 0010 backfills existing local runners.
"""

import importlib
import os
import sys
from types import ModuleType

# ---------------------------------------------------------------------------
# Minimal Django bootstrap — stub out netbox modules so the model file can be
# imported without a full NetBox installation.
# ---------------------------------------------------------------------------
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tests._minimal_settings")

if "tests._minimal_settings" not in sys.modules:
    settings_mod = ModuleType("tests._minimal_settings")
    settings_mod.DEBUG = True  # type: ignore[attr-defined]
    settings_mod.USE_I18N = False  # type: ignore[attr-defined]
    settings_mod.INSTALLED_APPS = [  # type: ignore[attr-defined]
        "django.contrib.contenttypes",
        "django.contrib.auth",
    ]
    settings_mod.DATABASES = {  # type: ignore[attr-defined]
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    }
    settings_mod.DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"  # type: ignore[attr-defined]
    settings_mod.SECRET_KEY = "test-secret-key-for-unit"  # type: ignore[attr-defined]
    sys.modules["tests._minimal_settings"] = settings_mod

# Stub netbox modules before Django setup
for _mod_name in ("netbox", "netbox.plugins", "netbox.models", "netbox.models.features"):
    if _mod_name not in sys.modules:
        sys.modules[_mod_name] = ModuleType(_mod_name)

sys.modules["netbox.plugins"].PluginConfig = type("PluginConfig", (), {})  # type: ignore[attr-defined]

import django  # noqa: E402

django.setup()

from django.db import models as django_models  # noqa: E402


class _StubNetBoxModel(django_models.Model):
    class Meta:
        abstract = True


class _StubJobsMixin:
    pass


sys.modules["netbox.models"].NetBoxModel = _StubNetBoxModel  # type: ignore[attr-defined]
sys.modules["netbox.models.features"].JobsMixin = _StubJobsMixin  # type: ignore[attr-defined]

# Stub netbox_zabbix_sync so SyncConfig import doesn't fail
for _mod_name in (
    "netbox_zabbix_sync",
    "netbox_zabbix_sync.modules",
    "netbox_zabbix_sync.modules.settings",
):
    if _mod_name not in sys.modules:
        sys.modules[_mod_name] = ModuleType(_mod_name)

sys.modules["netbox_zabbix_sync.modules.settings"].DEFAULT_CONFIG = {}  # type: ignore[attr-defined]

# Force-remove any prior stubs of the model module so the real module is imported
for _stale in (
    "netbox_zabbix_sync_plugin",
    "netbox_zabbix_sync_plugin.models",
    "netbox_zabbix_sync_plugin.models.synchronization_runner",
    "netbox_zabbix_sync_plugin.fields",
):
    sys.modules.pop(_stale, None)

# Now import the model
from django.db import connection  # noqa: E402
from django.db.utils import OperationalError  # noqa: E402

from netbox_zabbix_sync_plugin.models.connect_config import ConnectConfig  # noqa: E402
from netbox_zabbix_sync_plugin.models.sync_config import SyncConfig  # noqa: E402
from netbox_zabbix_sync_plugin.models.synchronization_runner import (  # noqa: E402
    RunnerMode,
    SynchronizationRunner,
)

# Create the table once at module level (may already exist from PBT test)
try:
    with connection.schema_editor() as schema_editor:
        schema_editor.create_model(SynchronizationRunner)
except OperationalError:
    pass  # Table already exists from another test module

# Saving a local runner also creates its ConnectConfig/SyncConfig rows
# (post_save signal), so their tables must exist too.
for _model in (ConnectConfig, SyncConfig):
    try:
        with connection.schema_editor() as schema_editor:
            schema_editor.create_model(_model)
    except OperationalError:
        pass  # Table already exists from another test module


_migration_0010 = importlib.import_module(
    "netbox_zabbix_sync_plugin.migrations.0010_create_missing_local_runner_configs"
)


class _CurrentApps:
    """Stand-in for the migration's historical ``apps``, returning the real models."""

    _models = {
        "SynchronizationRunner": SynchronizationRunner,
        "ConnectConfig": ConnectConfig,
        "SyncConfig": SyncConfig,
    }

    def get_model(self, app_label, model_name):
        return self._models[model_name]


def _cleanup():
    """Delete all rows. Django cannot cascade here: the plugin is not an installed app."""
    ConnectConfig.objects.all().delete()
    SyncConfig.objects.all().delete()
    SynchronizationRunner.objects.all().delete()


def _config_rows(runner):
    return (
        ConnectConfig.objects.filter(runner_id=runner.pk).count(),
        SyncConfig.objects.filter(runner_id=runner.pk).count(),
    )


def test_creating_local_runner_creates_config_rows():
    _cleanup()
    runner = SynchronizationRunner(name="local-runner", mode=RunnerMode.LOCAL)
    runner.save()
    assert _config_rows(runner) == (1, 1)


def test_creating_remote_runner_creates_no_config_rows():
    _cleanup()
    runner = SynchronizationRunner(name="remote-runner", mode=RunnerMode.REMOTE, url="http://sync:8000")
    runner.save()
    assert _config_rows(runner) == (0, 0)


def test_switching_runner_to_local_creates_config_rows():
    _cleanup()
    runner = SynchronizationRunner(name="switching-runner", mode=RunnerMode.REMOTE, url="http://sync:8000")
    runner.save()
    runner.mode = RunnerMode.LOCAL
    runner.save()
    assert _config_rows(runner) == (1, 1)


def test_saving_again_keeps_existing_config_rows():
    _cleanup()
    runner = SynchronizationRunner(name="resaved-runner", mode=RunnerMode.LOCAL)
    runner.save()
    ConnectConfig.objects.filter(runner_id=runner.pk).update(netbox_url="https://netbox.example.com")

    runner.description = "changed"
    runner.save()

    assert _config_rows(runner) == (1, 1)
    assert ConnectConfig.objects.get(runner_id=runner.pk).netbox_url == "https://netbox.example.com"


def test_fixture_loading_does_not_create_config_rows():
    _cleanup()
    runner = SynchronizationRunner(name="fixture-runner", mode=RunnerMode.LOCAL)
    runner.save_base(raw=True)
    assert _config_rows(runner) == (0, 0)


def test_migration_backfills_existing_local_runners_only():
    _cleanup()
    local = SynchronizationRunner(name="old-local", mode=RunnerMode.LOCAL)
    local.save()
    remote = SynchronizationRunner(name="old-remote", mode=RunnerMode.REMOTE, url="http://sync:8000")
    remote.save()
    # Simulate a runner created before the signal existed.
    ConnectConfig.objects.all().delete()
    SyncConfig.objects.all().delete()

    _migration_0010.create_missing_config_rows(_CurrentApps(), None)
    _migration_0010.create_missing_config_rows(_CurrentApps(), None)  # safe to run twice

    assert _config_rows(local) == (1, 1)
    assert _config_rows(remote) == (0, 0)


def test_migration_fills_sync_config_from_default_config(monkeypatch):
    _cleanup()
    settings_mod = sys.modules["netbox_zabbix_sync.modules.settings"]
    monkeypatch.setattr(settings_mod, "DEFAULT_CONFIG", {"device_cf": "sentinel"})
    local = SynchronizationRunner(name="old-local", mode=RunnerMode.LOCAL)
    local.save()
    SyncConfig.objects.all().delete()
    # Historical models in a migration do not run the custom SyncConfig.save(),
    # so the migration itself must fill in the defaults.
    monkeypatch.setattr(SyncConfig, "save", django_models.Model.save)

    _migration_0010.create_missing_config_rows(_CurrentApps(), None)

    assert SyncConfig.objects.get(runner_id=local.pk).config == {"device_cf": "sentinel"}
