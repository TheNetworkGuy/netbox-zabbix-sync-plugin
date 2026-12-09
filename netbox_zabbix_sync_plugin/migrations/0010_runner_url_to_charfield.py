"""Change SynchronizationRunner.url from URLField to CharField.

URLField uses Django's URLValidator which rejects bare hostnames like
``http://sync-webserver:8000`` (no TLD). CharField with
``validate_url_with_hostname`` allows Docker service names and short
hostnames, as migration 0004 did for the connect config URLs.
"""

from django.db import migrations, models

import netbox_zabbix_sync_plugin.validators


class Migration(migrations.Migration):
    dependencies = [
        ("netbox_zabbix_sync_plugin", "0009_service_account_lazy_lookup_permissions"),
    ]

    operations = [
        migrations.AlterField(
            model_name="synchronizationrunner",
            name="url",
            field=models.CharField(
                blank=True,
                max_length=200,
                validators=[netbox_zabbix_sync_plugin.validators.validate_url_with_hostname],
            ),
        ),
    ]
