"""
Unit tests for RelaxedURLField.

The field accepts URLs whose host is a short hostname without a TLD (Docker
service names), which Django's URLValidator rejects, and still refuses values
that are not http(s) URLs. Runs without a full Django app registry.
"""

import os
import sys
from types import ModuleType

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tests._minimal_settings")

if "tests._minimal_settings" not in sys.modules:
    settings_mod = ModuleType("tests._minimal_settings")
    settings_mod.DEBUG = True  # type: ignore[attr-defined]
    settings_mod.USE_I18N = False  # type: ignore[attr-defined]
    settings_mod.INSTALLED_APPS = []  # type: ignore[attr-defined]
    settings_mod.DATABASES = {}  # type: ignore[attr-defined]
    sys.modules["tests._minimal_settings"] = settings_mod

for mod_name in ("netbox", "netbox.plugins", "netbox.models"):
    if mod_name not in sys.modules:
        sys.modules[mod_name] = ModuleType(mod_name)

if not hasattr(sys.modules["netbox.plugins"], "PluginConfig"):
    sys.modules["netbox.plugins"].PluginConfig = type("PluginConfig", (), {})  # type: ignore[attr-defined]

import django  # noqa: E402

django.setup()

from django.core.exceptions import ValidationError  # noqa: E402

from netbox_zabbix_sync_plugin.form_fields import RelaxedURLField  # noqa: E402


@pytest.mark.parametrize(
    "url",
    [
        "http://sync-webserver:8000",
        "http://localhost:8007",
        "https://sync.example.com",
        "http://sync.example.com:8007/api",
    ],
)
def test_accepts_urls_with_and_without_tld(url):
    assert RelaxedURLField().clean(url) == url


@pytest.mark.parametrize("url", ["ftp://x", "not a url", "sync-webserver:8000"])
def test_rejects_values_that_are_not_http_urls(url):
    with pytest.raises(ValidationError):
        RelaxedURLField().clean(url)


def test_assume_scheme_is_prepended_when_missing():
    field = RelaxedURLField(assume_scheme="http")
    assert field.clean("sync-webserver:8000") == "http://sync-webserver:8000"


def test_assume_scheme_leaves_an_explicit_scheme_alone():
    field = RelaxedURLField(assume_scheme="http")
    assert field.clean("https://sync-webserver:8000") == "https://sync-webserver:8000"


def test_assume_scheme_does_not_rescue_invalid_values():
    field = RelaxedURLField(assume_scheme="http")
    for url in ("ftp://x", "not a url"):
        with pytest.raises(ValidationError):
            field.clean(url)


def test_empty_value_is_allowed_when_not_required():
    assert RelaxedURLField(required=False, assume_scheme="http").clean("") == ""
