"""Unit tests for probing a NetBox token against the permissions the sync needs."""

import sys
from types import ModuleType

import pytest
import requests

sys.modules.setdefault("netbox", ModuleType("netbox"))
_plugins = sys.modules.setdefault("netbox.plugins", ModuleType("netbox.plugins"))
if not hasattr(_plugins, "PluginConfig"):
    _plugins.PluginConfig = type("PluginConfig", (), {})

from netbox_zabbix_sync_plugin.services import permission_check  # noqa: E402
from netbox_zabbix_sync_plugin.services.permission_check import (  # noqa: E402
    NetBoxProbe,
    Status,
    TokenIdentity,
    check_permissions,
)
from netbox_zabbix_sync_plugin.services.permission_requirements import Need  # noqa: E402

V2_TOKEN = "nbt_abc123.secretvalue"


class FakeProbe:
    """In-memory NetBox: every endpoint is allowed unless listed in ``denied``."""

    def __init__(self, denied=(), identity_error=None):
        self.denied = set(denied)
        self.identity_error = identity_error
        self.probed: list[str] = []

    def identity(self):
        if self.identity_error:
            raise self.identity_error
        return TokenIdentity(username="sync-user", user_id=7)

    def probe(self, requirement):
        self.probed.append(requirement.api_path)
        if requirement.api_path in self.denied:
            return Status.DENIED, "403"
        return Status.GRANTED, ""


class FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code


@pytest.fixture(autouse=True)
def no_local_token(monkeypatch):
    # The local token lookup is the database boundary; these tests use a foreign token.
    monkeypatch.setattr(permission_check, "_find_local_token", lambda token, identity: None)


def result_for(report, codename):
    return next(r for r in report.results if r.requirement.codename == codename)


def test_missing_url_reports_error_without_contacting_netbox():
    probe = FakeProbe()
    report = check_permissions("", V2_TOKEN, {}, probe=probe)
    assert report.error == "The runner has no NetBox URL or token configured."
    assert probe.probed == []


def test_rejected_token_reports_http_status():
    error = requests.HTTPError(response=FakeResponse(403))
    report = check_permissions("http://netbox", V2_TOKEN, {}, probe=FakeProbe(identity_error=error))
    assert report.error == "NetBox rejected the token (HTTP 403). Check that it is valid and enabled."
    assert report.results == []


def test_unreachable_netbox_reports_url():
    error = requests.ConnectionError("refused")
    report = check_permissions("http://netbox", V2_TOKEN, {}, probe=FakeProbe(identity_error=error))
    assert report.error == "Could not reach NetBox at http://netbox."


def test_denied_device_roles_is_reported_as_required_and_denied():
    report = check_permissions("http://netbox", V2_TOKEN, {}, probe=FakeProbe(denied={"dcim/device-roles"}))
    result = result_for(report, "dcim.view_devicerole")
    assert (result.assessment.need, result.status) == (Need.REQUIRED, Status.DENIED)


def test_granted_view_permissions_are_reported_as_granted():
    report = check_permissions("http://netbox", V2_TOKEN, {}, probe=FakeProbe())
    assert result_for(report, "dcim.view_region").status is Status.GRANTED


def test_write_permissions_of_a_foreign_token_are_unverified():
    report = check_permissions("http://netbox", V2_TOKEN, {}, probe=FakeProbe())
    assert result_for(report, "dcim.change_device").status is Status.UNVERIFIED


def test_identity_of_the_token_is_reported():
    report = check_permissions("http://netbox", V2_TOKEN, {}, probe=FakeProbe())
    assert report.identity == TokenIdentity(username="sync-user", user_id=7)


def test_v2_token_uses_bearer_header():
    probe = NetBoxProbe("http://netbox/", V2_TOKEN)
    assert probe.session.headers["Authorization"] == f"Bearer {V2_TOKEN}"


def test_v1_token_uses_token_header():
    probe = NetBoxProbe("http://netbox", "0123456789abcdef")
    assert probe.session.headers["Authorization"] == "Token 0123456789abcdef"


@pytest.mark.parametrize(
    ("status_code", "expected"),
    [(200, Status.GRANTED), (403, Status.DENIED), (500, Status.ERROR)],
)
def test_probe_maps_http_status(monkeypatch, status_code, expected):
    probe = NetBoxProbe("http://netbox/", V2_TOKEN)
    calls = []

    def fake_get(url, params=None, timeout=None):
        calls.append((url, params))
        return FakeResponse(status_code)

    monkeypatch.setattr(probe.session, "get", fake_get)
    requirement = next(r for r in permission_check.REQUIREMENTS if r.api_path == "dcim/device-roles")
    assert probe.probe(requirement)[0] is expected
    assert calls == [("http://netbox/api/dcim/device-roles/", {"limit": 1, "brief": 1})]


def test_probe_reports_connection_failure_as_error(monkeypatch):
    probe = NetBoxProbe("http://netbox", V2_TOKEN)

    def fake_get(url, params=None, timeout=None):
        raise requests.ConnectionError("refused")

    monkeypatch.setattr(probe.session, "get", fake_get)
    requirement = permission_check.REQUIREMENTS[0]
    assert probe.probe(requirement)[0] is Status.ERROR
