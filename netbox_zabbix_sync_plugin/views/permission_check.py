"""Troubleshooting page: which NetBox permissions the runner's token has and needs."""

import logging

from django.shortcuts import render
from django.views.generic import View

from ..services import WebserverError, get_backend
from ..services.permission_check import PermissionReport, Status, check_permissions
from ..services.permission_requirements import REQUIREMENTS, Need, render_config_context_enabled
from .mixins import RunnerPermissionMixin

logger = logging.getLogger(__name__)

# Shown as the overall verdict, worst first
_PROBLEM_STATUSES = (Status.DENIED, Status.ERROR)


class PermissionCheckView(RunnerPermissionMixin, View):
    """Probe the runner's NetBox token against the permissions the sync needs."""

    template_name = "netbox_zabbix_sync_plugin/permission_check.html"
    # The page reveals what a stored token can access, so require change rights.
    runner_actions = {"GET": "change"}

    def get(self, request, pk):
        runner = self.get_runner(pk)
        # Need and Status are StrEnums; the template compares them to their string values.
        context = {"runner": runner}

        try:
            config = get_backend(runner).get_sync_config()
        except WebserverError as exc:
            context["config_error"] = exc.message
            config = {}
        except Exception:
            logger.exception("Permission check: could not load sync config for runner %s", pk)
            context["config_error"] = "Could not load the sync configuration; defaults are assumed."
            config = {}
        context["render_config_context"] = render_config_context_enabled(config)

        if runner.mode != "local":
            # Remote runners keep the NetBox token on the webserver; the API never returns it.
            context["remote"] = True
            context["requirements"] = [(req, req.assess(config)) for req in REQUIREMENTS]
            return render(request, self.template_name, context)

        connect = getattr(runner, "connect_config", None)
        report: PermissionReport = check_permissions(
            netbox_url=connect.netbox_url if connect else "",
            token=connect.netbox_token if connect else "",
            config=config,
        )
        context["report"] = report
        context["problems"] = [
            r for r in report.results if r.assessment.need is not Need.NOT_NEEDED and r.status in _PROBLEM_STATUSES
        ]
        return render(request, self.template_name, context)
