"""Integration tests for the status NetBox records for a SyncJob."""

import uuid
from unittest import mock

from core.choices import JobStatusChoices
from core.models import Job
from django.test import TestCase

from netbox_zabbix_sync_plugin.jobs import SyncJob
from netbox_zabbix_sync_plugin.models import ConnectConfig, SyncConfig, SynchronizationRunner, SyncLog
from netbox_zabbix_sync_plugin.models.sync_log import SyncLogStatus
from netbox_zabbix_sync_plugin.services import WebserverError


class SyncJobStatusTest(TestCase):
    def setUp(self):
        self.runner = SynchronizationRunner.objects.create(name="Local Runner", mode="local")

    def handle_job(self, runner, error=None):
        job = Job.objects.create(object=runner, name=SyncJob.name, job_id=uuid.uuid4())
        backend = mock.Mock()
        backend.trigger_sync.side_effect = error
        with mock.patch("netbox_zabbix_sync_plugin.jobs.get_backend", return_value=backend):
            SyncJob.handle(job)
        job.refresh_from_db()
        return job

    def log_messages(self, job):
        return " ".join(entry["message"] for entry in job.log_entries)

    def test_successful_sync_completes_the_job(self):
        job = self.handle_job(self.runner)
        self.assertEqual(job.status, JobStatusChoices.STATUS_COMPLETED)

    def test_unreachable_webserver_fails_the_job(self):
        job = self.handle_job(self.runner, WebserverError(0, "webserver unreachable"))
        self.assertEqual(job.status, JobStatusChoices.STATUS_FAILED)
        self.assertIn("webserver unreachable", self.log_messages(job))

    def test_runtime_error_fails_the_job(self):
        job = self.handle_job(self.runner, RuntimeError("missing connect config"))
        self.assertEqual(job.status, JobStatusChoices.STATUS_FAILED)
        self.assertIn("missing connect config", self.log_messages(job))

    def test_unexpected_error_marks_the_job_errored(self):
        job = self.handle_job(self.runner, ValueError("boom"))
        self.assertEqual(job.status, JobStatusChoices.STATUS_ERRORED)
        self.assertIn("boom", job.error)

    def test_job_without_runner_fails(self):
        job = self.handle_job(None)
        self.assertEqual(job.status, JobStatusChoices.STATUS_FAILED)


class LocalSyncJobStatusTest(TestCase):
    """Run the job through the real LocalBackend, replacing only the sync library."""

    def setUp(self):
        self.runner = SynchronizationRunner.objects.create(name="Local Runner", mode="local")
        ConnectConfig.objects.update_or_create(
            runner=self.runner,
            defaults={"netbox_url": "http://netbox", "zabbix_url": "http://zabbix"},
        )
        SyncConfig.objects.get_or_create(runner=self.runner)

    def handle_job(self, connected=True, error=None):
        sync = mock.Mock()
        sync.connect.return_value = connected
        sync.start.side_effect = error
        job = Job.objects.create(object=self.runner, name=SyncJob.name, job_id=uuid.uuid4())
        with mock.patch("netbox_zabbix_sync.Sync", return_value=sync):
            SyncJob.handle(job)
        job.refresh_from_db()
        return job, SyncLog.objects.get(runner=self.runner)

    def log_messages(self, job):
        return " ".join(entry["message"] for entry in job.log_entries)

    def test_successful_sync_completes_job_and_sync_log(self):
        job, sync_log = self.handle_job()
        self.assertEqual(job.status, JobStatusChoices.STATUS_COMPLETED)
        self.assertEqual(sync_log.status, SyncLogStatus.COMPLETED)

    def test_failed_connection_fails_job_and_sync_log(self):
        job, sync_log = self.handle_job(connected=False)
        self.assertEqual(job.status, JobStatusChoices.STATUS_FAILED)
        self.assertEqual(sync_log.status, SyncLogStatus.FAILED)
        self.assertIn("Could not connect", self.log_messages(job))

    def test_sync_exception_fails_job_and_sync_log(self):
        job, sync_log = self.handle_job(error=ValueError("boom"))
        self.assertEqual(job.status, JobStatusChoices.STATUS_FAILED)
        self.assertEqual(sync_log.status, SyncLogStatus.FAILED)
        self.assertIn("ValueError: boom", self.log_messages(job))
