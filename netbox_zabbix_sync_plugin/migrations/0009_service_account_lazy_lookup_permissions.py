"""Grant the service account read access to lazily fetched object types.

pynetbox fetches full details of nested objects whose attributes are not in
the brief representation. netbox-zabbix-sync triggers this for tenants (every
host with a tenant), virtual chassis (extended_virtual_chassis) and IP
addresses (extended_ips). Without view permission the sync fails with 403.
"""

from django.db import migrations

READ_PERM_NAME = "Netbox-Zabbix-sync read permissions"
OBJECT_TYPES = (
    ("tenancy", "tenant"),
    ("dcim", "virtualchassis"),
    ("ipam", "ipaddress"),
)


def add_permissions(apps, schema_editor):
    ObjectPermission = apps.get_model("users", "ObjectPermission")
    ContentType = apps.get_model("contenttypes", "ContentType")

    perm = ObjectPermission.objects.filter(name=READ_PERM_NAME).first()
    if perm is None:
        # No service account set up yet; the setup wizard grants these on creation.
        return
    for app_label, model in OBJECT_TYPES:
        ct = ContentType.objects.filter(app_label=app_label, model=model).first()
        if ct is not None:
            perm.object_types.add(ct.pk)


class Migration(migrations.Migration):
    dependencies = [
        ("netbox_zabbix_sync_plugin", "0008_service_account_devicerole_permission"),
    ]

    operations = [
        migrations.RunPython(add_permissions, migrations.RunPython.noop),
    ]
