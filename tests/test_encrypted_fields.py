"""Exercise the encrypted field helpers without a running NetBox instance."""

import base64
import hashlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest
from cryptography.fernet import Fernet


@pytest.fixture
def fields(monkeypatch):
    settings = SimpleNamespace(SECRET_KEY="synthetic-first-key")
    django = ModuleType("django")
    conf = ModuleType("django.conf")
    conf.settings = settings
    db = ModuleType("django.db")
    db.models = SimpleNamespace(CharField=object)
    for name, module in (("django", django), ("django.conf", conf), ("django.db", db)):
        monkeypatch.setitem(sys.modules, name, module)

    source = Path(__file__).resolve().parents[1] / "netbox_zabbix_sync_plugin" / "fields.py"
    spec = importlib.util.spec_from_file_location("encrypted_fields_under_test", source)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, settings


def test_encryption_reuses_derived_key_for_the_same_secret(fields, monkeypatch):
    module, settings = fields
    key = hashlib.pbkdf2_hmac("sha256", settings.SECRET_KEY.encode(), b"netbox-zabbix-sync-plugin", 100_000)
    existing = Fernet(base64.urlsafe_b64encode(key)).encrypt(b"existing value").decode()
    derive = Mock(wraps=hashlib.pbkdf2_hmac)
    monkeypatch.setattr(hashlib, "pbkdf2_hmac", derive)

    for sample in ("first", "second", "third"):
        assert module.decrypt_value(module.encrypt_value(sample)) == sample
    assert module.decrypt_value(existing) == "existing value"
    assert derive.call_count == 1

    settings.SECRET_KEY = "synthetic-second-key"
    assert module.decrypt_value(existing) == ""
    assert module.decrypt_value(module.encrypt_value("new secret")) == "new secret"
    assert derive.call_count == 2

    settings.SECRET_KEY = "synthetic-first-key"
    assert module.decrypt_value(existing) == "existing value"
    assert derive.call_count == 2
