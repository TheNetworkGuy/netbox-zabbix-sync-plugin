"""Custom form fields for the NetBox Zabbix Sync Plugin."""

from django import forms

from .validators import validate_url_with_hostname


class RelaxedURLField(forms.CharField):
    """A CharField that validates URLs but allows bare hostnames (e.g. http://netbox:8080).

    ``assume_scheme`` mirrors ``forms.URLField``: when set, a value entered
    without a scheme (``sync-webserver:8000``) gets that scheme prepended
    before validation.
    """

    def __init__(self, *, assume_scheme: str | None = None, **kwargs):
        kwargs.setdefault("max_length", 200)
        self.assume_scheme = assume_scheme
        super().__init__(**kwargs)
        self.validators.append(validate_url_with_hostname)

    def to_python(self, value: str | None) -> str:
        value = super().to_python(value)
        if value and self.assume_scheme and "://" not in value:
            value = f"{self.assume_scheme}://{value}"
        return value
