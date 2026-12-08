"""Create missing ConnectConfig/SyncConfig rows for existing local runners.

Until now these rows were only created when someone opened the runner's detail
page. New and updated runners get them from a post_save signal; this migration
backfills runners that were created before it.
"""

from django.db import migrations


def create_missing_config_rows(apps, schema_editor):
    from netbox_zabbix_sync.modules.settings import DEFAULT_CONFIG

    Runner = apps.get_model("netbox_zabbix_sync_plugin", "SynchronizationRunner")
    ConnectConfig = apps.get_model("netbox_zabbix_sync_plugin", "ConnectConfig")
    SyncConfig = apps.get_model("netbox_zabbix_sync_plugin", "SyncConfig")

    for runner in Runner.objects.filter(mode="local"):
        ConnectConfig.objects.get_or_create(runner_id=runner.pk)
        # Historical models do not run SyncConfig.save(), which normally fills in
        # the defaults, so set them here.
        SyncConfig.objects.get_or_create(runner_id=runner.pk, defaults={"config": dict(DEFAULT_CONFIG)})


class Migration(migrations.Migration):
    dependencies = [
        ("netbox_zabbix_sync_plugin", "0009_service_account_lazy_lookup_permissions"),
    ]

    operations = [
        migrations.RunPython(create_missing_config_rows, migrations.RunPython.noop),
    ]
