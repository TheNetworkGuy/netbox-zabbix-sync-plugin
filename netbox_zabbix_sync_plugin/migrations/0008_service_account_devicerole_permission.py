"""Grant the service account read access to device roles.

netbox-zabbix-sync 4.2.0 fetches ``dcim.device_roles`` at the start of every
sync. Service accounts created by earlier plugin versions lack that
permission, causing every sync to fail with HTTP 403. This adds
``dcim.devicerole`` to the existing read permission, if present.
"""

from django.db import migrations

READ_PERM_NAME = "Netbox-Zabbix-sync read permissions"


def add_devicerole_permission(apps, schema_editor):
    ObjectPermission = apps.get_model("users", "ObjectPermission")
    ContentType = apps.get_model("contenttypes", "ContentType")

    perm = ObjectPermission.objects.filter(name=READ_PERM_NAME).first()
    if perm is None:
        # No service account set up yet; the setup wizard grants it on creation.
        return
    ct = ContentType.objects.filter(app_label="dcim", model="devicerole").first()
    if ct is None:
        return
    perm.object_types.add(ct.pk)


class Migration(migrations.Migration):
    dependencies = [
        ("netbox_zabbix_sync_plugin", "0007_add_preferred_runner"),
        ("users", "0015_owner"),
    ]

    operations = [
        migrations.RunPython(add_devicerole_permission, migrations.RunPython.noop),
    ]
