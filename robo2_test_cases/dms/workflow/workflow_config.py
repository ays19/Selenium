"""Configuration & credential loader for the Robo2mation Workflow test suite."""
from __future__ import annotations

from pathlib import Path
import sys

WORKFLOW_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = WORKFLOW_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
# Keep WORKFLOW_DIR ahead of PROJECT_ROOT so `import common` resolves to workflow/common.py
if str(WORKFLOW_DIR) in sys.path:
    sys.path.remove(str(WORKFLOW_DIR))
sys.path.insert(0, str(WORKFLOW_DIR))

from env_config import (  # noqa: E402
    SHARED_ENV_FILE,
    EnvConfigError,
    UserProfile,
    active_excel_and_sheet as _active_excel_and_sheet,
    env_bool,
    env_secret,
    env_str,
    load_suite_env,
    normalize_base_url,
    require_env as _require_env,
    resolve_dir,
    shared_admin_credentials,
    shared_general_credentials,
)

WORKFLOW_ENV_FILE = WORKFLOW_DIR / ".env.workflow"
ENV_FILE = SHARED_ENV_FILE

# Precedence: OS/GUI environment variables > optional workflow/.env.workflow > shared dms/.env
load_suite_env(WORKFLOW_ENV_FILE)

ADMIN_ROLES = {
    "admin",
    "wf_admin",
    "permitted",
    "all_search_user",
    "approver",
    "unclaimed_user_1",
    "overdue_user",
}

GENERAL_ROLES = {
    "initiator",
    "general",
    "user",
    "non_permitted",
    "no_search_user",
    "related_assigned_user",
    "related_unassigned_user",
    "delegatee",
    "second_user",
    "back_task_user",
    "unclaimed_user_2",
}

SECOND_USER_FALLBACK_ROLES = {
    "second_user",
    "approver_2",
    "delegatee",
    "back_task_user",
    "unclaimed_user_2",
}


class WorkflowConfigError(EnvConfigError):
    """Raised when required Workflow account credentials or config are missing."""


# Shared environment & runner settings
BASE_URL: str = normalize_base_url(env_str("BASE_URL"))
TESTER_NAME: str = env_str("TESTER_NAME")
SHEET_NAME: str = env_str("WORKFLOW_SHEET_NAME", default="Workflow")
EXCEL_PATH: str = env_str("EXCEL_PATH")
EVIDENCE_LINK: str = env_str("EVIDENCE_LINK")
EVIDENCE_HEADER: str = env_str("EVIDENCE_HEADER", default="remark").lower()
HEADER_ROW: int = 4

try:
    DEFAULT_TIMEOUT: int = int(env_str("WORKFLOW_TIMEOUT", default="15"))
except ValueError:
    DEFAULT_TIMEOUT = 15

try:
    EMAIL_WAIT_TIMEOUT: int = int(env_str("WORKFLOW_EMAIL_TIMEOUT", default="90"))
except ValueError:
    EMAIL_WAIT_TIMEOUT = 90

OVERDUE_APP_ID: str = env_str("WORKFLOW_OVERDUE_APP_ID")
try:
    OVERDUE_WAIT_SECONDS: int = max(0, int(env_str("WORKFLOW_OVERDUE_WAIT_SECONDS", default="0")))
except ValueError:
    OVERDUE_WAIT_SECONDS = 0

# Shared directories
SCREENSHOT_DIR: Path = resolve_dir(
    "SCREENSHOT_DIR", "screenshots", base_dir=PROJECT_ROOT, create=True
)
DOWNLOAD_DIR: Path = resolve_dir(
    "DOWNLOAD_DIR", "downloads", base_dir=PROJECT_ROOT, create=True
)
SAMPLE_DIR: Path = resolve_dir(
    "SAMPLE_DIR", "test_files", base_dir=PROJECT_ROOT, create=False
)
ALLURE_RESULTS_DIR: Path = resolve_dir(
    "WORKFLOW_ALLURE_RESULTS_DIR",
    "allure-results",
    fallback_keys=("ALLURE_RESULTS_DIR",),
    base_dir=PROJECT_ROOT,
    create=True,
)

# Application routes
ROUTE_NEW_CASE: str = "/workflow/case/new_case"
ROUTE_INBOX: str = "/workflow/case/inbox/"
ROUTE_DRAFT: str = "/workflow/case/draft"
ROUTE_QUERY: str = "/workflow/case/query/"
ROUTE_AT_RISK: str = "/workflow/case/risk/"
ROUTE_OVERDUE: str = "/workflow/case/overdue/"
ROUTE_UNCLAIMED: str = "/workflow/case/non_claimed"
ROUTE_PARTICIPATED: str = "/workflow/case/participated"
ROUTE_SELF_DELEGATION: str = "/delegate_user/"
ROUTE_MANAGE_DELEGATION: str = "/workflow/manage_process/delegatee/"
ROUTE_REASSIGN: str = "/workflow/manage_process/reassign"


def route_url(route: str) -> str:
    """Return full URL for a relative Workflow route or pass through an absolute URL."""
    raw = (route or "").strip()
    if raw.startswith(("http://", "https://")):
        return raw
    if not BASE_URL:
        raise WorkflowConfigError(f"Set BASE_URL in {ENV_FILE}, then run again.")
    if not raw.startswith("/"):
        raw = "/" + raw
    return f"{BASE_URL}{raw}"


def page_load_strategy() -> str:
    """Return Chrome pageLoadStrategy ('eager' by default for faster page transitions)."""
    val = env_str("WORKFLOW_PAGE_LOAD_STRATEGY", default="eager").strip().lower()
    return val if val in ("normal", "eager", "none") else "eager"


def active_download_dir(worker_tag: str = "") -> Path:
    """Return an isolated download directory for the current worker or standalone run."""
    base = DOWNLOAD_DIR.resolve()
    target = (base / f"wf_{worker_tag}") if worker_tag else base
    target.mkdir(parents=True, exist_ok=True)
    return target


def admin_credentials() -> tuple[str, str]:
    """Resolve primary admin/approver credentials from env."""
    return shared_admin_credentials(
        user_keys=("WORKFLOW_ADMIN_USERNAME",),
        pass_keys=("WORKFLOW_ADMIN_PASSWORD",),
    )


def general_credentials() -> tuple[str, str]:
    """Resolve general/initiator credentials from env."""
    return shared_general_credentials(
        user_keys=("WORKFLOW_GENERAL_USERNAME",),
        pass_keys=("WORKFLOW_GENERAL_PASSWORD",),
    )


def get_profile(role_key: str) -> UserProfile:
    """Resolve credentials for a Workflow role from shared dms/.env or overrides."""
    key = (role_key or "").strip().lower()
    if not key:
        raise WorkflowConfigError("Role key must not be empty.")

    prefix = f"WORKFLOW_PROFILE_{key.upper()}"
    override_user = env_str(f"{prefix}_USERNAME")
    override_pass = env_secret(f"{prefix}_PASSWORD")

    if override_user and override_pass:
        return UserProfile(role=key, username=override_user, password=override_pass)

    if key in ADMIN_ROLES:
        username, password = admin_credentials()
        username = override_user or username
        password = override_pass or password
        hint = (
            "ADMIN_USERNAME and ADMIN_PASSWORD "
            "(or WORKFLOW_ADMIN_USERNAME / WORKFLOW_ADMIN_PASSWORD)"
        )
    elif key in GENERAL_ROLES or key in SECOND_USER_FALLBACK_ROLES:
        other_u = env_str("OTHER_USERNAME")
        other_p = env_secret("OTHER_PASSWORD")
        if key in SECOND_USER_FALLBACK_ROLES and other_u and other_p:
            username, password = other_u, other_p
        else:
            username, password = general_credentials()
        username = override_user or username
        password = override_pass or password
        hint = (
            f"{prefix}_USERNAME / {prefix}_PASSWORD or "
            "GENERAL_USERNAME / GENERAL_PASSWORD (or WORKFLOW_GENERAL_*)"
        )
    else:
        username = override_user
        password = override_pass
        hint = f"{prefix}_USERNAME and {prefix}_PASSWORD"

    if not username or not password:
        raise WorkflowConfigError(
            f"Missing credentials for role '{role_key}'. Set {hint} in {ENV_FILE}."
        )
    return UserProfile(role=key, username=username, password=password)


def imap_settings() -> dict[str, object] | None:
    """Return optional IMAP email verification settings, or None if unconfigured."""
    host = env_str("WORKFLOW_IMAP_HOST")
    user = env_str("WORKFLOW_IMAP_USER")
    password = env_secret("WORKFLOW_IMAP_PASSWORD").replace(" ", "")
    if not (host and user and password):
        return None
    port_raw = env_str("WORKFLOW_IMAP_PORT", default="993")
    try:
        port = int(port_raw)
    except ValueError:
        port = 993
    folder = env_str("WORKFLOW_IMAP_FOLDER", default="INBOX")
    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "folder": folder,
    }


def email_settings() -> dict[str, object] | None:
    """Return configured email verification settings (Outlook desktop or IMAP), or None."""
    backend = env_str("WORKFLOW_EMAIL_BACKEND").lower()
    outlook_account = env_str("WORKFLOW_OUTLOOK_ACCOUNT")
    if backend == "outlook" or (not backend and outlook_account):
        return {
            "backend": "outlook",
            "account": outlook_account or env_str("WORKFLOW_IMAP_USER"),
        }

    imap_cfg = imap_settings()
    if imap_cfg:
        return {"backend": "imap", **imap_cfg}
    return None


def is_headless() -> bool:
    return env_bool("WORKFLOW_HEADLESS", "HEADLESS", default=False)


def require_email_check() -> bool:
    return env_bool("WORKFLOW_REQUIRE_EMAIL", default=False)


def allow_approver_reassign() -> bool:
    """Whether multi-step approval tests may delegate/reassign unconfigured approvers."""
    return env_bool("WORKFLOW_ALLOW_APPROVER_REASSIGN", default=True)


def reuse_inbox_case() -> bool:
    """Whether action tests may reuse an existing Inbox case instead of initiating a fresh one."""
    return env_bool("WORKFLOW_REUSE_INBOX_CASE", default=False)


def require_env(name: str, hint: str = "") -> str:
    return _require_env(name, hint, env_file=ENV_FILE, error_cls=WorkflowConfigError)


def active_excel_and_sheet() -> tuple[str, str]:
    """Read active EXCEL_PATH and sheet name, honoring GUI/OS overrides first."""
    try:
        return _active_excel_and_sheet(
            SHEET_NAME,
            "WORKFLOW_SHEET_NAME",
            fallback_excel=EXCEL_PATH,
            base_dir=PROJECT_ROOT,
        )
    except EnvConfigError as exc:
        raise WorkflowConfigError(str(exc)) from exc
