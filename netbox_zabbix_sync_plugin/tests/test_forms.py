"""
Form and model validation tests for the runner URL.

A remote runner's webserver URL may be a Docker service name or other short
hostname without a TLD (e.g. ``http://sync-webserver:8000``).
"""

from django.core.exceptions import ValidationError
from django.test import TestCase

from netbox_zabbix_sync_plugin.forms import (
    SetupWizardStep1Form,
    SynchronizationRunnerBulkEditForm,
    SynchronizationRunnerForm,
    SynchronizationRunnerImportForm,
)
from netbox_zabbix_sync_plugin.models import SynchronizationRunner

SHORT_HOSTNAME_URL = "http://sync-webserver:8000"
INVALID_URLS = ("ftp://x", "not a url")


class RunnerURLModelTest(TestCase):
    """SynchronizationRunner.url validation."""

    def _runner(self, url):
        return SynchronizationRunner(name="Remote Runner", mode="remote", url=url, token="secret")

    def test_short_hostname_is_accepted(self):
        self._runner(SHORT_HOSTNAME_URL).full_clean()

    def test_invalid_urls_are_rejected(self):
        for url in INVALID_URLS:
            with self.subTest(url=url), self.assertRaises(ValidationError) as ctx:
                self._runner(url).full_clean()
            self.assertIn("url", ctx.exception.message_dict)


class RunnerURLFormTest(TestCase):
    """Runner add/edit, bulk edit, bulk import and setup wizard forms."""

    def _runner_form(self, url):
        return SynchronizationRunnerForm(
            data={"name": "Remote Runner", "mode": "remote", "url": url, "token": "secret"}
        )

    def test_runner_form_accepts_short_hostname(self):
        form = self._runner_form(SHORT_HOSTNAME_URL)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["url"], SHORT_HOSTNAME_URL)

    def test_runner_form_assumes_http(self):
        form = self._runner_form("sync-webserver:8000")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["url"], SHORT_HOSTNAME_URL)

    def test_runner_form_rejects_invalid_urls(self):
        for url in INVALID_URLS:
            with self.subTest(url=url):
                form = self._runner_form(url)
                self.assertFalse(form.is_valid())
                self.assertIn("url", form.errors)

    def test_bulk_edit_form_field_accepts_short_hostname(self):
        field = SynchronizationRunnerBulkEditForm.base_fields["url"]
        self.assertEqual(field.clean(SHORT_HOSTNAME_URL), SHORT_HOSTNAME_URL)

    def test_bulk_edit_form_field_rejects_invalid_urls(self):
        field = SynchronizationRunnerBulkEditForm.base_fields["url"]
        for url in INVALID_URLS:
            with self.subTest(url=url), self.assertRaises(ValidationError):
                field.clean(url)

    def test_import_form_accepts_short_hostname(self):
        form = SynchronizationRunnerImportForm(
            data={"name": "Imported Runner", "mode": "remote", "url": SHORT_HOSTNAME_URL, "token": "secret"}
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_import_form_rejects_invalid_urls(self):
        for url in INVALID_URLS:
            with self.subTest(url=url):
                form = SynchronizationRunnerImportForm(
                    data={"name": "Imported Runner", "mode": "remote", "url": url, "token": "secret"}
                )
                self.assertFalse(form.is_valid())
                self.assertIn("url", form.errors)

    def test_wizard_step1_accepts_short_hostname(self):
        form = SetupWizardStep1Form(data={"mode": "remote", "url": SHORT_HOSTNAME_URL, "token": "secret"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["url"], SHORT_HOSTNAME_URL)

    def test_wizard_step1_rejects_invalid_urls(self):
        for url in INVALID_URLS:
            with self.subTest(url=url):
                form = SetupWizardStep1Form(data={"mode": "remote", "url": url, "token": "secret"})
                self.assertFalse(form.is_valid())
                self.assertIn("url", form.errors)
