"""Integration tests for the permission check against real NetBox users and tokens.

View access is probed over HTTP, so a fake probe stands in for the NetBox API.
Write access and constraints are read from the database, which is real here.
"""

from unittest import mock

from core.models import ObjectType
from dcim.models import Device
from django.test import TestCase
from django.urls import reverse
from extras.models import JournalEntry
from users.models import Group, ObjectPermission, Token, User

from netbox_zabbix_sync_plugin.models import ConnectConfig, SyncConfig, SynchronizationRunner
from netbox_zabbix_sync_plugin.services.permission_check import Status, TokenIdentity, check_permissions

PASSWORD = "Test-Passw0rd!"


class AllowAllProbe:
    """Fake NetBox API that grants every view request for the given user."""

    def __init__(self, user):
        self.user = user

    def identity(self):
        return TokenIdentity(username=self.user.username, user_id=self.user.pk)

    def probe(self, requirement):
        return Status.GRANTED, ""


def grant(model, actions, *, user=None, group=None, constraints=None):
    perm = ObjectPermission.objects.create(
        name=f"{model._meta.model_name} {'/'.join(actions)} {ObjectPermission.objects.count()}",
        actions=actions,
        constraints=constraints,
    )
    perm.object_types.set([ObjectType.objects.get_for_model(model)])
    if user:
        perm.users.add(user)
    if group:
        perm.groups.add(group)
    return perm


def v2_token(user, *, write_enabled=True):
    token = Token(user=user, write_enabled=write_enabled)
    token.save()
    return f"nbt_{token.key}.{token.token}"


class PermissionCheckDatabaseTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="sync-user", password=PASSWORD)

    def check(self, token, config=None):
        report = check_permissions("http://netbox", token, config or {}, probe=AllowAllProbe(self.user))
        return {r.requirement.codename: r for r in report.results}, report

    def test_local_v2_token_is_matched_to_its_user(self):
        _, report = self.check(v2_token(self.user))
        self.assertEqual(report.local_token.user, self.user)

    def test_missing_change_permission_is_denied(self):
        results, _ = self.check(v2_token(self.user))
        self.assertEqual(results["dcim.change_device"].status, Status.DENIED)

    def test_change_permission_via_group_is_granted(self):
        group = Group.objects.create(name="sync-writers")
        self.user.groups.add(group)
        grant(Device, ["change"], group=group)
        results, _ = self.check(v2_token(self.user))
        self.assertEqual(results["dcim.change_device"].status, Status.GRANTED)

    def test_token_without_write_access_denies_writes(self):
        grant(Device, ["change"], user=self.user)
        results, _ = self.check(v2_token(self.user, write_enabled=False))
        self.assertEqual(results["dcim.change_device"].detail, "The token has write access disabled.")

    def test_constrained_view_permission_is_flagged(self):
        grant(Device, ["view"], user=self.user, constraints={"name": "only-this-one"})
        results, _ = self.check(v2_token(self.user))
        self.assertEqual(results["dcim.view_device"].status, Status.CONSTRAINED)

    def test_unconstrained_permission_wins_over_constrained_one(self):
        grant(Device, ["view"], user=self.user, constraints={"name": "only-this-one"})
        grant(Device, ["view"], user=self.user)
        results, _ = self.check(v2_token(self.user))
        self.assertEqual(results["dcim.view_device"].status, Status.GRANTED)

    def test_journal_add_permission_is_checked_when_journaling(self):
        grant(JournalEntry, ["add"], user=self.user)
        results, _ = self.check(v2_token(self.user), {"create_journal": "true"})
        self.assertEqual(results["extras.add_journalentry"].status, Status.GRANTED)

    def test_superuser_write_access_is_granted(self):
        self.user.is_superuser = True
        self.user.save()
        results, _ = self.check(v2_token(self.user))
        self.assertEqual(results["dcim.change_device"].status, Status.GRANTED)

    def test_token_of_another_user_id_is_not_treated_as_local(self):
        other = User.objects.create_user(username="other", password=PASSWORD)
        report = check_permissions("http://netbox", v2_token(other), {}, probe=AllowAllProbe(self.user))
        self.assertIsNone(report.local_token)

    def test_local_key_with_wrong_secret_is_not_treated_as_local(self):
        # A server under the attacker's control can echo any user ID; only the secret proves ownership.
        key = v2_token(self.user)[len("nbt_") :].split(".", 1)[0]
        _, report = self.check(f"nbt_{key}.not-the-real-secret")
        self.assertIsNone(report.local_token)


class PermissionCheckViewTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.runner = SynchronizationRunner.objects.create(name="Check Runner", mode="local")
        ConnectConfig.objects.create(runner=cls.runner)
        SyncConfig.objects.create(runner=cls.runner)
        cls.remote = SynchronizationRunner.objects.create(
            name="Remote Runner", mode="remote", url="http://webserver:8007", token="t"
        )

    def setUp(self):
        user = User.objects.create_user(username="viewer", password=PASSWORD, is_superuser=True)
        self.client.force_login(user)

    def test_local_runner_without_netbox_url_shows_configuration_error(self):
        url = reverse("plugins:netbox_zabbix_sync_plugin:permission_check", kwargs={"pk": self.runner.pk})
        response = self.client.get(url)
        self.assertContains(response, "The runner has no NetBox URL or token configured.")

    def test_remote_runner_lists_requirements_without_probing(self):
        url = reverse("plugins:netbox_zabbix_sync_plugin:permission_check", kwargs={"pk": self.remote.pk})
        with mock.patch("netbox_zabbix_sync_plugin.views.permission_check.get_backend") as get_backend:
            get_backend.return_value.get_sync_config.return_value = {}
            response = self.client.get(url)
        self.assertContains(response, "dcim.devicerole")
