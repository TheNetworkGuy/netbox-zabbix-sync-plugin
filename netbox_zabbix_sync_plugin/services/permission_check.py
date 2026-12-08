"""Check a NetBox API token against the permissions the sync needs.

View permissions are probed with the token itself (``GET ?limit=1``), so the
result reflects exactly what the sync will see. Write permissions cannot be
probed without side effects; they are read from the local database when the
token belongs to this NetBox instance.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

import requests

from .permission_requirements import REQUIREMENTS, Assessment, PermissionRequirement

logger = logging.getLogger(__name__)

PROBE_TIMEOUT = 10
_MAX_WORKERS = 8


class Status(StrEnum):
    GRANTED = "granted"
    DENIED = "denied"
    # Granted, but object permission constraints may hide some objects
    CONSTRAINED = "constrained"
    UNVERIFIED = "unverified"
    ERROR = "error"


@dataclass(frozen=True)
class TokenIdentity:
    """Who the token authenticates as, according to NetBox."""

    username: str
    user_id: int | None


@dataclass
class LocalToken:
    """The token's user and flags, when the token exists in this database."""

    user: Any
    write_enabled: bool


@dataclass
class CheckResult:
    requirement: PermissionRequirement
    assessment: Assessment
    status: Status
    detail: str = ""


@dataclass
class PermissionReport:
    error: str = ""
    identity: TokenIdentity | None = None
    local_token: LocalToken | None = None
    results: list[CheckResult] = field(default_factory=list)


class Probe(Protocol):
    """Read-only access to the NetBox API with the token under test."""

    def identity(self) -> TokenIdentity: ...

    def probe(self, requirement: PermissionRequirement) -> tuple[Status, str]: ...


def _auth_header(token: str) -> str:
    # Same rule as pynetbox: v2 tokens (nbt_<key>.<secret>) use Bearer.
    if token.startswith("nbt_") and "." in token:
        return f"Bearer {token}"
    return f"Token {token}"


class NetBoxProbe:
    """Minimal HTTP client that issues read-only requests with the runner's token."""

    def __init__(self, base_url: str, token: str, timeout: int = PROBE_TIMEOUT):
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({"Authorization": _auth_header(token), "Accept": "application/json"})
        self.timeout = timeout

    def get(self, path: str, params: dict[str, Any] | None = None) -> requests.Response:
        return self.session.get(f"{self.base_url}/api/{path}/", params=params, timeout=self.timeout)

    def identity(self) -> TokenIdentity:
        response = self.get("authentication-check")
        response.raise_for_status()
        data = response.json()
        return TokenIdentity(username=str(data.get("username", "")), user_id=data.get("id"))

    def probe(self, requirement: PermissionRequirement) -> tuple[Status, str]:
        try:
            response = self.get(requirement.api_path, {"limit": 1, "brief": 1})
        except requests.RequestException as exc:
            logger.warning("Permission probe for %s failed: %s", requirement.api_path, exc)
            return Status.ERROR, "Request failed; see the NetBox log for details."
        if response.status_code == 200:
            return Status.GRANTED, ""
        if response.status_code == 403:
            return Status.DENIED, "NetBox returned 403 Forbidden for this endpoint."
        return Status.ERROR, f"Unexpected HTTP {response.status_code}."


def _find_local_token(token: str, identity: TokenIdentity) -> LocalToken | None:
    """Return the token's local user when the token was issued by this NetBox.

    The identity comes from the (possibly untrusted) server at ``netbox_url``,
    so a local row is only trusted when the full token matches it, exactly as
    NetBox's own token authentication does.
    """
    from users.models import Token

    try:
        if token.startswith("nbt_") and "." in token:
            key, secret = token[len("nbt_") :].split(".", 1)
            obj = Token.objects.select_related("user").filter(version=2, key=key).first()
            # The key is public; only the secret proves this is the same token.
            if obj is not None and not obj.validate(secret):
                obj = None
        else:
            obj = Token.objects.select_related("user").filter(version=1, plaintext=token).first()
    except Exception:
        logger.exception("Looking up the runner token in the local database failed")
        return None
    # Guard against a token of another NetBox instance that happens to share a key
    if obj is None or obj.user_id != identity.user_id:
        return None
    return LocalToken(user=obj.user, write_enabled=bool(obj.write_enabled))


def _has_constraints(user: Any, requirement: PermissionRequirement) -> bool:
    """True when every matching ObjectPermission is limited by constraints."""
    from core.models import ObjectType
    from django.db.models import Q
    from users.models import ObjectPermission

    object_type = ObjectType.objects.filter(app_label=requirement.app_label, model=requirement.model).first()
    if object_type is None:
        return False
    perms = ObjectPermission.objects.filter(
        Q(users=user) | Q(groups__in=user.groups.all()),
        enabled=True,
        object_types=object_type,
        actions__contains=[requirement.action],
    ).distinct()
    constraints = [perm.constraints for perm in perms]
    return bool(constraints) and all(constraints)


def _check_local(local: LocalToken, requirement: PermissionRequirement) -> tuple[Status, str]:
    user = local.user
    if requirement.action != "view" and not local.write_enabled:
        return Status.DENIED, "The token has write access disabled."
    if user.is_superuser:
        return Status.GRANTED, "Superuser."
    if not user.has_perm(requirement.codename):
        return Status.DENIED, f"User '{user.username}' lacks {requirement.codename}."
    if _has_constraints(user, requirement):
        return Status.CONSTRAINED, "Granted with constraints; some objects may be hidden."
    return Status.GRANTED, ""


def check_permissions(
    netbox_url: str,
    token: str,
    config: dict[str, Any],
    probe: Probe | None = None,
) -> PermissionReport:
    """Evaluate every requirement for ``config`` against the given token."""
    report = PermissionReport()
    if not netbox_url or not token:
        report.error = "The runner has no NetBox URL or token configured."
        return report

    probe = probe or NetBoxProbe(netbox_url, token)
    try:
        report.identity = probe.identity()
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "?"
        report.error = f"NetBox rejected the token (HTTP {status}). Check that it is valid and enabled."
        return report
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Permission check could not reach NetBox at %s: %s", netbox_url, exc)
        report.error = f"Could not reach NetBox at {netbox_url}."
        return report

    report.local_token = _find_local_token(token, report.identity)

    assessments = [(req, req.assess(config)) for req in REQUIREMENTS]
    probeable = [req for req, _ in assessments if req.probeable]
    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
        probed = dict(zip(probeable, pool.map(probe.probe, probeable), strict=True))

    for req, assessment in assessments:
        if req in probed:
            status, detail = probed[req]
            # The API only says 200/403; the database can tell about constraints.
            if status is Status.GRANTED and report.local_token and not report.local_token.user.is_superuser:
                if _has_constraints(report.local_token.user, req):
                    status, detail = Status.CONSTRAINED, "Granted with constraints; some objects may be hidden."
        elif report.local_token:
            status, detail = _check_local(report.local_token, req)
        else:
            status = Status.UNVERIFIED
            detail = "Write permissions can only be verified for tokens issued by this NetBox instance."
        report.results.append(CheckResult(req, assessment, status, detail))
    return report
