"""Tests for the data migrations that extend the service account's read permission.

CI migrates an empty database, where the read permission does not exist yet. These
tests exercise the upgrade path of existing installs by calling the migration
functions against a pre-existing permission.
"""

import importlib

from core.models import ObjectType
from django.apps import apps
from django.test import TestCase
from users.models import ObjectPermission

READ_PERM_NAME = "Netbox-Zabbix-sync read permissions"

migration_0008 = importlib.import_module(
    "netbox_zabbix_sync_plugin.migrations.0008_service_account_devicerole_permission"
)
migration_0009 = importlib.import_module(
    "netbox_zabbix_sync_plugin.migrations.0009_service_account_lazy_lookup_permissions"
)


def object_types(perm):
    return set(perm.object_types.values_list("app_label", "model"))


class ServiceAccountPermissionMigrationTest(TestCase):
    def create_read_permission(self):
        perm = ObjectPermission.objects.create(name=READ_PERM_NAME, actions=["view"])
        perm.object_types.set([ObjectType.objects.get(app_label="dcim", model="device")])
        return perm

    def test_0008_adds_devicerole_to_existing_read_permission(self):
        perm = self.create_read_permission()
        migration_0008.add_devicerole_permission(apps, None)
        self.assertEqual(object_types(perm), {("dcim", "device"), ("dcim", "devicerole")})

    def test_0009_adds_lazy_lookup_types_to_existing_read_permission(self):
        perm = self.create_read_permission()
        migration_0009.add_permissions(apps, None)
        self.assertEqual(
            object_types(perm),
            {("dcim", "device"), ("tenancy", "tenant"), ("dcim", "virtualchassis"), ("ipam", "ipaddress")},
        )

    def test_0008_without_read_permission_creates_nothing(self):
        migration_0008.add_devicerole_permission(apps, None)
        self.assertFalse(ObjectPermission.objects.filter(name=READ_PERM_NAME).exists())

    def test_0009_without_read_permission_creates_nothing(self):
        migration_0009.add_permissions(apps, None)
        self.assertFalse(ObjectPermission.objects.filter(name=READ_PERM_NAME).exists())
