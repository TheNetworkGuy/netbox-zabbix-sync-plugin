"""NetBox permissions needed by the netbox-zabbix-sync library (v4.2.0).

Derived from the library source: every NetBox API call it makes, including the
implicit ones pynetbox performs when a nested object attribute is not part of
the brief representation (lazy ``full_details()`` loading). A missing view
permission on any of these makes the whole sync run fail with HTTP 403.

This module has no Django dependency so it can be unit tested in isolation.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Need(StrEnum):
    """How strongly the current configuration depends on a permission."""

    REQUIRED = "required"
    # Only used when the synced objects carry certain data (e.g. a tenant)
    DATA_DEPENDENT = "data_dependent"
    NOT_NEEDED = "not_needed"


# Library defaults for the keys that influence permissions (settings.DEFAULT_CONFIG).
_DEFAULTS: dict[str, Any] = {
    "sync_devices": True,
    "sync_vms": False,
    "create_journal": False,
    "templates_config_context": False,
    "extended_virtual_chassis": False,
    "extended_ips": False,
    "clustering": False,
    "render_config_context": False,
}


def _flag(config: dict[str, Any], key: str) -> bool:
    """Read a boolean setting; the plugin stores values as strings."""
    value = config.get(key, _DEFAULTS[key])
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
    return bool(value)


@dataclass(frozen=True)
class Assessment:
    need: Need
    reason: str


@dataclass(frozen=True)
class PermissionRequirement:
    """One NetBox permission the sync may use."""

    app_label: str
    model: str
    action: str  # view, change or add
    label: str
    # REST path below /api/, used to probe view access with the runner's token
    api_path: str
    assess: Callable[[dict[str, Any]], Assessment]

    @property
    def object_type(self) -> str:
        return f"{self.app_label}.{self.model}"

    @property
    def codename(self) -> str:
        """Django permission name, e.g. ``dcim.change_device``."""
        return f"{self.app_label}.{self.action}_{self.model}"

    @property
    def probeable(self) -> bool:
        """View access can be tested with a harmless GET; writes cannot."""
        return self.action == "view"


def _always(reason: str) -> Callable[[dict[str, Any]], Assessment]:
    return lambda _config: Assessment(Need.REQUIRED, reason)


def _when(key: str, reason: str, need: Need = Need.REQUIRED) -> Callable[[dict[str, Any]], Assessment]:
    def assess(config: dict[str, Any]) -> Assessment:
        if _flag(config, key):
            return Assessment(need, reason)
        return Assessment(Need.NOT_NEEDED, f"{key} is disabled.")

    return assess


def _when_any_sync(reason: str, need: Need = Need.REQUIRED) -> Callable[[dict[str, Any]], Assessment]:
    def assess(config: dict[str, Any]) -> Assessment:
        if _flag(config, "sync_devices") or _flag(config, "sync_vms"):
            return Assessment(need, reason)
        return Assessment(Need.NOT_NEEDED, "Both sync_devices and sync_vms are disabled.")

    return assess


def _site(config: dict[str, Any]) -> Assessment:
    reason = "Full site details are fetched for every host with a site (region and site group for hostgroups)."
    if _flag(config, "sync_devices"):
        return Assessment(Need.REQUIRED, reason)
    if _flag(config, "sync_vms"):
        return Assessment(Need.DATA_DEPENDENT, "Only for VMs assigned to a site. " + reason)
    return Assessment(Need.NOT_NEEDED, "Both sync_devices and sync_vms are disabled.")


def _device_type(config: dict[str, Any]) -> Assessment:
    if not _flag(config, "sync_devices"):
        return Assessment(Need.NOT_NEEDED, "sync_devices is disabled.")
    if _flag(config, "templates_config_context"):
        return Assessment(Need.NOT_NEEDED, "Templates come from config context (templates_config_context).")
    return Assessment(Need.REQUIRED, "Zabbix templates are read from the device type custom field (template_cf).")


def _virtual_chassis(config: dict[str, Any]) -> Assessment:
    if _flag(config, "sync_devices") and _flag(config, "extended_virtual_chassis"):
        return Assessment(
            Need.DATA_DEPENDENT,
            "Only for devices in a virtual chassis: chassis and member details are fetched.",
        )
    return Assessment(Need.NOT_NEEDED, "extended_virtual_chassis is disabled.")


def _device_change(config: dict[str, Any]) -> Assessment:
    if not _flag(config, "sync_devices"):
        return Assessment(Need.NOT_NEEDED, "sync_devices is disabled.")
    reason = "The Zabbix host ID is written to the device custom field (device_cf)."
    if _flag(config, "clustering"):
        reason += " With clustering, the ID is also moved between virtual chassis members after a failover."
    return Assessment(Need.REQUIRED, reason)


REQUIREMENTS: tuple[PermissionRequirement, ...] = (
    PermissionRequirement(
        "dcim",
        "device",
        "view",
        "Devices",
        "dcim/devices",
        _always("Checked on connect to verify API access, even when device sync is disabled."),
    ),
    PermissionRequirement("dcim", "device", "change", "Devices", "dcim/devices", _device_change),
    PermissionRequirement(
        "dcim",
        "devicerole",
        "view",
        "Device roles",
        "dcim/device-roles",
        _always("All roles are listed on every run for hostgroup role traversal."),
    ),
    PermissionRequirement(
        "dcim",
        "region",
        "view",
        "Regions",
        "dcim/regions",
        _always("All regions are listed on every run for nested hostgroups."),
    ),
    PermissionRequirement(
        "dcim",
        "sitegroup",
        "view",
        "Site groups",
        "dcim/site-groups",
        _always("All site groups are listed on every run for nested hostgroups."),
    ),
    PermissionRequirement("dcim", "site", "view", "Sites", "dcim/sites", _site),
    PermissionRequirement(
        "extras",
        "customfield",
        "view",
        "Custom fields",
        "extras/custom-fields",
        _when_any_sync("Custom fields are listed to validate the hostgroup format."),
    ),
    PermissionRequirement("dcim", "devicetype", "view", "Device types", "dcim/device-types", _device_type),
    PermissionRequirement(
        "tenancy",
        "tenant",
        "view",
        "Tenants",
        "tenancy/tenants",
        _when_any_sync(
            "Only for hosts with a tenant: the tenant group is looked up for hostgroups, "
            "regardless of the hostgroup format.",
            Need.DATA_DEPENDENT,
        ),
    ),
    PermissionRequirement(
        "virtualization",
        "virtualmachine",
        "view",
        "Virtual machines",
        "virtualization/virtual-machines",
        _when("sync_vms", "Virtual machines are listed for sync."),
    ),
    PermissionRequirement(
        "virtualization",
        "virtualmachine",
        "change",
        "Virtual machines",
        "virtualization/virtual-machines",
        _when("sync_vms", "The Zabbix host ID is written to the VM custom field (device_cf)."),
    ),
    PermissionRequirement(
        "virtualization",
        "cluster",
        "view",
        "Clusters",
        "virtualization/clusters",
        _when(
            "sync_vms",
            "Only for VMs in a cluster: the cluster type is looked up for hostgroups.",
            Need.DATA_DEPENDENT,
        ),
    ),
    PermissionRequirement(
        "dcim", "virtualchassis", "view", "Virtual chassis", "dcim/virtual-chassis", _virtual_chassis
    ),
    PermissionRequirement(
        "ipam",
        "ipaddress",
        "view",
        "IP addresses",
        "ipam/ip-addresses",
        _when(
            "extended_ips",
            "Only for hosts with a primary or OOB IP: full IP details are fetched.",
            Need.DATA_DEPENDENT,
        ),
    ),
    PermissionRequirement(
        "extras",
        "journalentry",
        "add",
        "Journal entries",
        "extras/journal-entries",
        _when("create_journal", "Journal entries are created on changes."),
    ),
)


def render_config_context_enabled(config: dict[str, Any]) -> bool:
    """Jinja templates receive the full NetBox API, so their needs can't be derived."""
    return _flag(config, "render_config_context")
