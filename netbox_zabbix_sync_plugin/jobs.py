"""
Background jobs for the Zabbix Sync Plugin.

SyncJob uses NetBox's JobRunner system to execute periodic syncs.
"""

from core.exceptions import JobFailed
from netbox.jobs import JobRunner

from .services import WebserverError, get_backend


class SyncJob(JobRunner):
    """Periodic sync job that calls the webserver /sync endpoint."""

    class Meta:
        name = "Synchronization Job"

    def run(self, *args, **kwargs):
        # JobRunner.handle() marks the job as completed unless run() raises.
        runner = self.job.object
        if not runner:
            self.logger.error("SyncJob: no runner associated with job %s", self.job.pk)
            raise JobFailed("No runner associated with this job")

        try:
            backend = get_backend(runner)
            backend.trigger_sync({}, background=False)
        except (WebserverError, RuntimeError) as e:
            self.logger.error("SyncJob: sync failed for runner %s: %s", runner.name, e)
            raise JobFailed(str(e)) from e
        except Exception:
            self.logger.exception("SyncJob: unexpected error for runner %s", runner.name)
            raise

        self.logger.info("SyncJob: sync completed for runner %s", runner.name)
