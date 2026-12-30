"""A value that cannot be decrypted is logged, not silently dropped."""

import importlib.util
import logging
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from cryptography.fernet import Fernet

FIELDS = Path(__file__).parent.parent / "netbox_zabbix_sync_plugin" / "fields.py"


@pytest.fixture
def fields(monkeypatch):
    django = ModuleType("django")
    conf = ModuleType("django.conf")
    conf.settings = SimpleNamespace(SECRET_KEY="current-key")  # type: ignore[attr-defined]
    db = ModuleType("django.db")
    db.models = SimpleNamespace(CharField=type("CharField", (), {}))  # type: ignore[attr-defined]
    for name, mod in (("django", django), ("django.conf", conf), ("django.db", db)):
        monkeypatch.setitem(sys.modules, name, mod)

    spec = importlib.util.spec_from_file_location("plugin_fields_under_test", FIELDS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_round_trip(fields):
    assert fields.decrypt_value(fields.encrypt_value("secret")) == "secret"


def test_wrong_key_returns_empty_and_logs_without_value(fields, caplog):
    foreign = Fernet(Fernet.generate_key()).encrypt(b"secret").decode()

    with caplog.at_level(logging.WARNING):
        assert fields.decrypt_value(foreign) == ""

    assert "SECRET_KEY" in caplog.text
    assert foreign not in caplog.text


def test_other_errors_are_not_swallowed(fields, monkeypatch):
    def broken():
        raise RuntimeError("boom")

    monkeypatch.setattr(fields, "_get_fernet", broken)

    with pytest.raises(RuntimeError):
        fields.decrypt_value("anything")
