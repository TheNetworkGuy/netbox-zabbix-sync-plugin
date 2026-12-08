"""Unit tests for deriving needed NetBox permissions from the sync configuration."""

import sys
from types import ModuleType

import pytest

sys.modules.setdefault("netbox", ModuleType("netbox"))
_plugins = sys.modules.setdefault("netbox.plugins", ModuleType("netbox.plugins"))
if not hasattr(_plugins, "PluginConfig"):
    _plugins.PluginConfig = type("PluginConfig", (), {})

from netbox_zabbix_sync_plugin.services.permission_requirements import (  # noqa: E402
    REQUIREMENTS,
    Need,
    render_config_context_enabled,
)


def needs(config: dict) -> dict[str, Need]:
    """Map ``app.action_model`` to its Need for the given config."""
    return {req.codename: req.assess(config).need for req in REQUIREMENTS}


def test_requirement_codenames_are_unique():
    codenames = [req.codename for req in REQUIREMENTS]
    assert len(codenames) == len(set(codenames))


def test_default_config_requires_device_sync_permissions():
    required = {name for name, need in needs({}).items() if need is Need.REQUIRED}
    assert required == {
        "dcim.view_device",
        "dcim.change_device",
        "dcim.view_devicerole",
        "dcim.view_region",
        "dcim.view_sitegroup",
        "dcim.view_site",
        "extras.view_customfield",
        "dcim.view_devicetype",
    }


def test_default_config_does_not_need_vm_or_journal_permissions():
    result = needs({})
    assert result["virtualization.view_virtualmachine"] is Need.NOT_NEEDED
    assert result["virtualization.change_virtualmachine"] is Need.NOT_NEEDED
    assert result["virtualization.view_cluster"] is Need.NOT_NEEDED
    assert result["extras.add_journalentry"] is Need.NOT_NEEDED


def test_tenant_view_is_data_dependent_whenever_hosts_are_synced():
    assert needs({})["tenancy.view_tenant"] is Need.DATA_DEPENDENT


@pytest.mark.parametrize("value", [True, "true", "True", "1"])
def test_sync_vms_enabled_requires_vm_permissions_and_cluster_when_used(value):
    result = needs({"sync_vms": value})
    assert result["virtualization.view_virtualmachine"] is Need.REQUIRED
    assert result["virtualization.change_virtualmachine"] is Need.REQUIRED
    assert result["virtualization.view_cluster"] is Need.DATA_DEPENDENT


def test_string_false_disables_a_flag():
    assert needs({"sync_devices": "false"})["dcim.change_device"] is Need.NOT_NEEDED


def test_device_view_stays_required_when_device_sync_is_disabled():
    # Sync.connect() counts devices to validate the token, regardless of sync_devices.
    assert needs({"sync_devices": False})["dcim.view_device"] is Need.REQUIRED


def test_no_host_sync_does_not_need_custom_fields_sites_or_tenants():
    result = needs({"sync_devices": False, "sync_vms": False})
    assert result["extras.view_customfield"] is Need.NOT_NEEDED
    assert result["dcim.view_site"] is Need.NOT_NEEDED
    assert result["tenancy.view_tenant"] is Need.NOT_NEEDED


def test_vm_only_sync_needs_sites_only_for_vms_with_a_site():
    assert needs({"sync_devices": False, "sync_vms": True})["dcim.view_site"] is Need.DATA_DEPENDENT


def test_templates_from_config_context_do_not_need_device_types():
    assert needs({"templates_config_context": True})["dcim.view_devicetype"] is Need.NOT_NEEDED


def test_extended_virtual_chassis_needs_virtual_chassis_when_used():
    assert needs({})["dcim.view_virtualchassis"] is Need.NOT_NEEDED
    assert needs({"extended_virtual_chassis": True})["dcim.view_virtualchassis"] is Need.DATA_DEPENDENT


def test_extended_ips_needs_ip_addresses_when_used():
    assert needs({})["ipam.view_ipaddress"] is Need.NOT_NEEDED
    assert needs({"extended_ips": True})["ipam.view_ipaddress"] is Need.DATA_DEPENDENT


def test_create_journal_requires_adding_journal_entries():
    assert needs({"create_journal": "true"})["extras.add_journalentry"] is Need.REQUIRED


def test_clustering_is_mentioned_in_the_device_change_reason():
    req = next(r for r in REQUIREMENTS if r.codename == "dcim.change_device")
    assert "failover" in req.assess({"clustering": True}).reason


def test_only_view_requirements_are_probeable():
    assert {req.action for req in REQUIREMENTS if req.probeable} == {"view"}


def test_render_config_context_flag_is_detected():
    assert render_config_context_enabled({"render_config_context": "true"}) is True
    assert render_config_context_enabled({}) is False
