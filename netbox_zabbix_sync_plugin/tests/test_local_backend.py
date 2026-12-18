"""Integration tests for running a sync through the LocalBackend."""

from unittest import mock

from django.test import TestCase
from pynetbox.core.query import RequestError

from netbox_zabbix_sync_plugin.models import SynchronizationRunner, SyncLog
from netbox_zabbix_sync_plugin.models.sync_log import SyncLogStatus
from netbox_zabbix_sync_plugin.services.local_backend import LocalBackend

DENIED_URL = "http://netbox/api/dcim/device-roles/?limit=0"


def forbidden_response():
    response = mock.Mock(status_code=403, reason="Forbidden", url=DENIED_URL)
    response.json.return_value = {"detail": "You do not have permission to perform this action."}
    return response


class ExecuteSyncTest(TestCase):
    def setUp(self):
        runner = SynchronizationRunner.objects.create(name="Local Runner", mode="local")
        self.sync_log = SyncLog.objects.create(runner=runner, log_level="WARNING")

    def run_sync(self, sync):
        with mock.patch("netbox_zabbix_sync.Sync", return_value=sync):
            error = LocalBackend._execute_sync(
                {
                    "config": {},
                    "nb_host": "http://netbox",
                    "nb_token": "token",
                    "zbx_host": "http://zabbix",
                    "zbx_user": "",
                    "zbx_pass": "",
                    "zbx_token": "",
                    "device_filter": None,
                    "vm_filter": None,
                    "log_level": 30,
                    "sync_log_pk": self.sync_log.pk,
                    "runner_name": "Local Runner",
                }
            )
        self.sync_log.refresh_from_db()
        return error

    def forbidden_sync(self):
        sync = mock.Mock()
        sync.connect.return_value = True
        sync.start.side_effect = RequestError(forbidden_response())
        return sync

    def test_forbidden_netbox_request_marks_sync_log_failed(self):
        self.run_sync(self.forbidden_sync())
        self.assertEqual(self.sync_log.status, SyncLogStatus.FAILED)

    def test_forbidden_netbox_request_writes_denied_url_to_sync_log(self):
        self.run_sync(self.forbidden_sync())
        self.assertIn(f"NetBox denied access to {DENIED_URL} (403 Forbidden)", self.sync_log.output)

    def test_forbidden_netbox_request_returns_the_denied_url(self):
        self.assertIn(DENIED_URL, self.run_sync(self.forbidden_sync()))

    def test_successful_sync_returns_no_error(self):
        sync = mock.Mock()
        sync.connect.return_value = True
        self.assertIsNone(self.run_sync(sync))
        self.assertEqual(self.sync_log.status, SyncLogStatus.COMPLETED)
