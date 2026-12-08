"""
Permission tests for the plugin's custom views.

testing/configuration.py exempts all view permissions, so these tests switch
that off to exercise the real checks.
"""

from dataclasses import dataclass, field
from unittest import mock

from core.models import ObjectType
from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from django.test import TestCase, override_settings
from django.urls import URLPattern, reverse
from extras.models import CustomField
from netbox.views.generic import ObjectChangeLogView, ObjectJobsView
from netbox.views.generic.base import BaseMultiObjectView, BaseObjectView
from users.models import ObjectPermission, User
from virtualization.models import VirtualMachine

from netbox_zabbix_sync_plugin.models import ConnectConfig, SyncConfig, SynchronizationRunner, SyncLog
from netbox_zabbix_sync_plugin.urls import urlpatterns
from netbox_zabbix_sync_plugin.views.mixins import RunnerPermissionMixin
from netbox_zabbix_sync_plugin.views.setup_wizard import SESSION_RUNNER_ID, SESSION_STEP

PASSWORD = "Test-Passw0rd!"
URL_PREFIX = "plugins:netbox_zabbix_sync_plugin:"


def grant(user, model, actions, constraints=None):
    """Give ``user`` an ObjectPermission on ``model`` for ``actions``."""
    perm = ObjectPermission.objects.create(
        name=f"{user.username} {model._meta.model_name} {'/'.join(actions)} {ObjectPermission.objects.count()}",
        actions=actions,
        constraints=constraints,
    )
    perm.object_types.set([ObjectType.objects.get_for_model(model)])
    perm.users.add(user)
    return perm


@dataclass
class Route:
    """One URL + method of a custom view, and the runner action it requires."""

    name: str
    method: str
    action: str
    # Whether the URL targets a specific runner (so constraints can exclude it → 404)
    runner_scoped: bool = True
    data: dict = field(default_factory=dict)


# Every custom view, per method. Keep in sync with urls.py (test_every_custom_view_is_covered checks this).
ROUTES = (
    Route("connect_config", "get", "view"),
    Route("connect_config_edit", "get", "change"),
    Route("connect_config_edit", "post", "change"),
    Route("sync_config", "get", "view"),
    Route("sync_config_edit", "get", "change"),
    Route("sync_config_edit", "post", "change"),
    Route("sync_config_import", "get", "change"),
    Route("sync_config_import", "post", "change"),
    Route("sync_config_delete_key", "post", "change"),
    Route("permission_check", "get", "change"),
    Route("sync_schedule", "get", "view"),
    Route("sync_schedule", "post", "change", data={"action": "unknown"}),
    Route("sync_log_list", "get", "view"),
    Route("sync_log_detail", "get", "view"),
    Route("sync_log_poll", "get", "view"),
    Route("runner_sync_status", "get", "view"),
    Route("zabbix_tab_fetch", "get", "view"),
    Route("schedule_synchronization", "get", "view", runner_scoped=False),
    Route("schedule_synchronization", "post", "change", runner_scoped=False),
    Route("force_sync_device", "post", "change", runner_scoped=False),
    Route("force_sync_vm", "post", "change", runner_scoped=False),
    Route("setup_wizard_step1", "get", "add", runner_scoped=False),
    Route("setup_wizard_step1", "post", "add", runner_scoped=False),
    Route("setup_wizard_step2", "get", "change", runner_scoped=False),
    Route("setup_wizard_step2", "post", "change", runner_scoped=False),
    Route("setup_wizard_step3", "get", "change", runner_scoped=False),
    Route("setup_wizard_step3", "post", "change", runner_scoped=False),
    Route("setup_wizard_step4", "get", "change", runner_scoped=False),
    Route("setup_wizard_step4", "post", "change", runner_scoped=False),
)


@override_settings(EXEMPT_VIEW_PERMISSIONS=[], LOGIN_REQUIRED=True)
class PermissionTestBase(TestCase):
    """Shared fixtures: a local runner with config, a device and a VM linked to Zabbix."""

    @classmethod
    def setUpTestData(cls):
        cls.runner = SynchronizationRunner.objects.create(name="Permission Runner", mode="local")
        ConnectConfig.objects.create(runner=cls.runner, zabbix_url="")
        SyncConfig.objects.create(runner=cls.runner)
        cls.sync_log = SyncLog.objects.create(runner=cls.runner)

        site = Site.objects.create(name="Permission Site", slug="permission-site")
        manufacturer = Manufacturer.objects.create(name="Permission Vendor", slug="permission-vendor")
        device_type = DeviceType.objects.create(manufacturer=manufacturer, model="Model", slug="model")
        role = DeviceRole.objects.create(name="Permission Role", slug="permission-role")

        hostid_cf = CustomField.objects.create(name="zabbix_hostid", type="integer")
        hostid_cf.object_types.set(
            [ObjectType.objects.get_for_model(Device), ObjectType.objects.get_for_model(VirtualMachine)]
        )

        cls.device = Device.objects.create(
            name="permission-device",
            site=site,
            device_type=device_type,
            role=role,
            custom_field_data={"zabbix_hostid": 101},
        )
        cls.vm = VirtualMachine.objects.create(name="permission-vm", custom_field_data={"zabbix_hostid": 102})

    def make_user(self, username):
        user = User.objects.create_user(username=username, password=PASSWORD)
        self.client.login(username=username, password=PASSWORD)
        return user

    def url_for(self, route):
        if route.name in ("sync_log_detail", "sync_log_poll"):
            return reverse(URL_PREFIX + route.name, kwargs={"pk": self.sync_log.pk})
        if route.name == "sync_config_delete_key":
            return reverse(URL_PREFIX + route.name, kwargs={"pk": self.runner.pk, "key": "tag_name"})
        if route.name == "zabbix_tab_fetch":
            query = f"?runner_pk={self.runner.pk}&object_type=device&object_pk={self.device.pk}"
            return reverse(URL_PREFIX + route.name) + query
        if route.name == "force_sync_device":
            return reverse(URL_PREFIX + route.name, kwargs={"pk": self.device.pk})
        if route.name == "force_sync_vm":
            return reverse(URL_PREFIX + route.name, kwargs={"pk": self.vm.pk})
        if not route.runner_scoped:
            return reverse(URL_PREFIX + route.name)
        return reverse(URL_PREFIX + route.name, kwargs={"pk": self.runner.pk})

    def request(self, route):
        # Force sync would start a real sync; the permission check happens before the backend is used.
        with mock.patch("netbox_zabbix_sync_plugin.views.force_sync.get_backend"):
            return getattr(self.client, route.method)(self.url_for(route), route.data)

    def check_routes(self, routes, is_expected, describe_expected):
        """Request every route and fail once, listing the routes with an unexpected response.

        Not subTest(): Django's parallel runner drops subtest failures without tblib.
        """
        wrong = []
        for route in routes:
            try:
                response = self.request(route)
            except Exception as exc:  # A crashing view is a wrong result too
                wrong.append(f"{route.method.upper()} {route.name}: raised {exc!r}")
                continue
            if not is_expected(response):
                wrong.append(f"{route.method.upper()} {route.name}: HTTP {response.status_code}")
        self.assertEqual(wrong, [], f"Expected {describe_expected}")


class RouteMatrixTest(PermissionTestBase):
    """Run every route in ROUTES with users holding different permissions."""

    def test_user_without_permissions_gets_403(self):
        self.make_user("no-permissions")
        self.check_routes(ROUTES, lambda r: r.status_code == 403, "HTTP 403")

    def test_view_permission_is_not_enough_to_change(self):
        user = self.make_user("view-only")
        grant(user, SynchronizationRunner, ["view"])
        routes = [r for r in ROUTES if r.action in ("change", "add")]
        self.check_routes(routes, lambda r: r.status_code == 403, "HTTP 403")

    def test_constraints_excluding_the_runner_give_404(self):
        user = self.make_user("constrained")
        grant(user, SynchronizationRunner, ["view", "change"], constraints={"name": "Some other runner"})
        grant(user, Device, ["view"])
        routes = [r for r in ROUTES if r.runner_scoped]
        self.check_routes(routes, lambda r: r.status_code == 404, "HTTP 404")

    def test_required_permission_is_enough(self):
        wrong = []
        for route in ROUTES:
            user = self.make_user(f"allowed-{route.name}-{route.method}")
            grant(user, SynchronizationRunner, [route.action])
            grant(user, Device, ["view"])
            grant(user, VirtualMachine, ["view"])
            try:
                status = self.request(route).status_code
            except Exception as exc:
                wrong.append(f"{route.method.upper()} {route.name}: raised {exc!r}")
                continue
            if status in (403, 404) or status >= 500:
                wrong.append(f"{route.method.upper()} {route.name}: HTTP {status}")
        self.assertEqual(wrong, [], "Expected a normal response with exactly the required permission")


class DeviceAndVMPermissionTest(PermissionTestBase):
    """Checks on the device or VM a view acts on."""

    def _runner_changer(self, username):
        user = self.make_user(username)
        grant(user, SynchronizationRunner, ["view", "change"])
        return user

    def test_force_sync_requires_device_view_permission(self):
        self._runner_changer("no-device-view")
        with mock.patch("netbox_zabbix_sync_plugin.views.force_sync.get_backend") as get_backend:
            response = self.client.post(reverse(URL_PREFIX + "force_sync_device", kwargs={"pk": self.device.pk}))
        self.assertEqual(response.status_code, 404)
        get_backend.assert_not_called()

    def test_force_sync_uses_a_runner_the_user_may_change(self):
        user = self._runner_changer("device-viewer")
        grant(user, Device, ["view"])
        with mock.patch("netbox_zabbix_sync_plugin.views.force_sync.get_backend") as get_backend:
            response = self.client.post(reverse(URL_PREFIX + "force_sync_device", kwargs={"pk": self.device.pk}))
        self.assertEqual(response.status_code, 302)
        get_backend.assert_called_once_with(self.runner)

    def test_zabbix_tab_fetch_requires_object_view_permission(self):
        self._runner_changer("fetch-no-device")
        url = reverse(URL_PREFIX + "zabbix_tab_fetch")
        response = self.client.get(
            url, {"runner_pk": self.runner.pk, "object_type": "device", "object_pk": self.device.pk}
        )
        self.assertEqual(response.status_code, 404)

    def test_zabbix_tab_fetch_rejects_raw_host_ids(self):
        self._runner_changer("fetch-raw-hostid")
        response = self.client.get(
            reverse(URL_PREFIX + "zabbix_tab_fetch"), {"runner_pk": self.runner.pk, "hostid": 101}
        )
        self.assertEqual(response.status_code, 400)

    def test_schedule_sync_form_only_offers_permitted_objects(self):
        user = self._runner_changer("form-viewer")
        grant(user, Device, ["view"], constraints={"name": "some-other-device"})
        response = self.client.get(reverse(URL_PREFIX + "schedule_synchronization"))
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertEqual(list(form.fields["runner"].queryset), [self.runner])
        self.assertFalse(form.fields["device"].queryset.exists())
        self.assertFalse(form.fields["vm"].queryset.exists())

    def test_device_zabbix_tab_hidden_without_runner_permission(self):
        user = self.make_user("tab-no-runner")
        grant(user, Device, ["view"])
        response = self.client.get(reverse("dcim:device_zabbix", kwargs={"pk": self.device.pk}))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["tab_hidden"])

    def test_device_zabbix_tab_respects_device_constraints(self):
        user = self.make_user("tab-constrained-device")
        grant(user, Device, ["view"], constraints={"name": "some-other-device"})
        grant(user, SynchronizationRunner, ["view"])
        response = self.client.get(reverse("dcim:device_zabbix", kwargs={"pk": self.device.pk}))
        self.assertEqual(response.status_code, 404)


class SetupWizardPermissionTest(PermissionTestBase):
    """The wizard must not let users do things they could not do by hand."""

    def test_local_mode_requires_user_management_permissions(self):
        user = self.make_user("wizard-local")
        grant(user, SynchronizationRunner, ["add", "change"])
        data = {"mode": "local", "deployment_type": "docker", "service_account_password": PASSWORD}
        with mock.patch("netbox_zabbix_sync_plugin.views.setup_wizard.ensure_service_account") as ensure:
            response = self.client.post(reverse(URL_PREFIX + "setup_wizard_step1"), data)
        self.assertEqual(response.status_code, 403)
        ensure.assert_not_called()

    def test_remote_mode_cannot_overwrite_a_runner_the_user_may_not_change(self):
        existing = SynchronizationRunner.objects.create(
            name="Existing Remote", mode="remote", url="http://webserver.example.com:8007", token="original-token"
        )
        user = self.make_user("wizard-remote")
        grant(user, SynchronizationRunner, ["add"])
        data = {"mode": "remote", "url": existing.url, "token": "attacker-token"}
        with mock.patch("netbox_zabbix_sync_plugin.views.setup_wizard.HMACClient") as client:
            response = self.client.post(reverse(URL_PREFIX + "setup_wizard_step1"), data)
        self.assertEqual(response.status_code, 403)
        client.assert_not_called()
        existing.refresh_from_db()
        self.assertEqual(existing.token, "original-token")

    def test_bootstrap_requires_permission_for_each_selected_option(self):
        user = self.make_user("wizard-bootstrap")
        grant(user, SynchronizationRunner, ["change"])
        session = self.client.session
        session[SESSION_RUNNER_ID] = self.runner.pk
        session[SESSION_STEP] = 4
        session.save()
        custom_fields_before = CustomField.objects.count()

        response = self.client.post(reverse(URL_PREFIX + "setup_wizard_step4"), {"create_custom_fields": "on"})

        self.assertEqual(response.status_code, 403)
        self.assertEqual(CustomField.objects.count(), custom_fields_before)


class RouteCoverageTest(TestCase):
    """Fail when a new custom view is added without a permission check or a test route."""

    # NetBox views that enforce permissions themselves
    NETBOX_PERMISSION_VIEWS = (BaseObjectView, BaseMultiObjectView, ObjectChangeLogView, ObjectJobsView)

    def test_every_custom_view_is_covered(self):
        tested_names = {route.name for route in ROUTES}
        problems = []
        for pattern in urlpatterns:
            assert isinstance(pattern, URLPattern)
            view_class = pattern.callback.view_class  # type: ignore[attr-defined]
            if issubclass(view_class, self.NETBOX_PERMISSION_VIEWS):
                continue
            if not issubclass(view_class, RunnerPermissionMixin):
                problems.append(f"{view_class.__name__} ({pattern.name}) does not use RunnerPermissionMixin")
            if pattern.name not in tested_names:
                problems.append(f"'{pattern.name}' is missing from ROUTES in test_permissions.py")
        self.assertEqual(problems, [])
