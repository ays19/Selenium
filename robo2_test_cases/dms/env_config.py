"""Shared environment, credential, and path loader for DMS, Report, Configurable, and Workflow suites."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from dotenv import dotenv_values, load_dotenv

SUITE_ROOT = Path(__file__).resolve().parent
SHARED_ENV_FILE = SUITE_ROOT / ".env"


class EnvConfigError(RuntimeError):
    """Raised when required configuration or environment variables are missing."""


@dataclass(frozen=True)
class UserProfile:
    """Resolved authentication profile for a suite role."""

    role: str
    username: str
    password: str


def load_suite_env(*extra_env_files: Path) -> None:
    """Load optional suite-local env overrides followed by the shared dms/.env.

    Precedence (highest to lowest):
    1. Existing OS / CI / GUI environment variables (override=False)
    2. Optional suite-local env files passed via *extra_env_files
    3. Shared dms/.env
    """
    for env_file in extra_env_files:
        if env_file and env_file.is_file():
            load_dotenv(env_file, override=False)
    if SHARED_ENV_FILE.is_file():
        load_dotenv(SHARED_ENV_FILE, override=False)


def env_str(*keys: str, default: str = "") -> str:
    """Return the first non-empty stripped environment value across ``keys``."""
    for key in keys:
        if not key:
            continue
        raw = os.getenv(key)
        if raw is not None and raw.strip():
            return raw.strip()
    return default


def env_secret(*keys: str, default: str = "") -> str:
    """Return the first non-empty raw environment value without stripping whitespace."""
    for key in keys:
        if not key:
            continue
        raw = os.getenv(key)
        if raw:
            return raw
    return default


def env_bool(*keys: str, default: bool = False) -> bool:
    """Return a boolean parsed from the first non-empty key across ``keys``."""
    raw = env_str(*keys)
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def normalize_base_url(raw: str) -> str:
    """Normalize a user-supplied base URL into canonical 'scheme://host[:port][/path]' form.

    Examples:
        'ecmv6.robo2mation.com/'       -> 'https://ecmv6.robo2mation.com'
        'https://client.com/login/'    -> 'https://client.com'
        'http://192.168.1.50:8000/'    -> 'http://192.168.1.50:8000'
    """
    cleaned = (raw or "").strip()
    if not cleaned:
        return ""
    if "://" not in cleaned:
        cleaned = "https://" + cleaned
    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/")
    if path.lower().endswith("/login"):
        path = path[: -len("/login")].rstrip("/")
    if not netloc:
        return cleaned.rstrip("/")
    return urlunsplit((scheme, netloc, path, "", "")).rstrip("/")


def validate_base_url(raw: str) -> tuple[bool, str]:
    """Validate and normalize a Base URL.

    Returns ``(True, normalized_url)`` on success, or ``(False, error_message)`` on failure.
    """
    cleaned = (raw or "").strip()
    if not cleaned:
        return False, "Base URL cannot be empty. Enter a URL such as https://ecmv6.robo2mation.com"
    if any(ch.isspace() for ch in cleaned):
        return False, f"Base URL must not contain spaces: {cleaned!r}"
    normalized = normalize_base_url(cleaned)
    parsed = urlsplit(normalized)
    if parsed.scheme not in ("http", "https"):
        return False, f"Base URL must use http:// or https:// (got '{parsed.scheme}://')."
    if not parsed.netloc or not parsed.hostname:
        return False, f"Base URL must include a valid host name: {cleaned!r}"
    if parsed.hostname.lower() == "your_base_url":
        return False, "Replace placeholder 'your_base_url' with a real customer Base URL."
    return True, normalized


def same_base_url(current_url: str, base_url: str) -> bool:
    """Return True when ``current_url`` belongs to ``base_url`` (tolerant of casing and http->https)."""
    if not current_url or not base_url:
        return False
    cur = urlsplit(current_url.strip())
    base = urlsplit(normalize_base_url(base_url))
    if not cur.netloc or not base.netloc:
        return current_url.strip().lower().startswith(base_url.strip().lower())
    if cur.netloc.lower() != base.netloc.lower():
        return False
    base_path = base.path.rstrip("/")
    if not base_path:
        return True
    cur_path = cur.path.rstrip("/")
    return cur_path == base_path or cur_path.startswith(base_path + "/")


def resolve_default_base_url(base_dir: Path = SUITE_ROOT) -> str:
    """Resolve the default Base URL from OS environment first, then ``<base_dir>/.env``."""
    env_val = (os.environ.get("BASE_URL") or "").strip()
    if env_val:
        return normalize_base_url(env_val)
    env_file = Path(base_dir) / ".env"
    if env_file.is_file():
        try:
            vals = dotenv_values(env_file)
            file_val = (vals.get("BASE_URL") or "").strip()
            if file_val:
                return normalize_base_url(file_val)
        except Exception:
            pass
    return ""


def save_env_key(env_file: Path, key: str, value: str) -> None:
    """Update or append ``KEY=VALUE`` in a dotenv file while preserving comments and other keys."""
    env_path = Path(env_file)
    lines: list[str] = []
    if env_path.is_file():
        lines = env_path.read_text(encoding="utf-8", errors="replace").splitlines()

    updated = False
    new_lines: list[str] = []
    for line in lines:
        stripped = line.lstrip()
        if not stripped.startswith("#") and "=" in stripped and stripped.split("=", 1)[0].strip() == key:
            if not updated:
                new_lines.append(f"{key}={value}")
                updated = True
            continue
        new_lines.append(line)

    if not updated:
        new_lines.append(f"{key}={value}")

    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def resolve_dir(
    env_key: str,
    default_name: str,
    *,
    fallback_keys: tuple[str, ...] = (),
    base_dir: Path = SUITE_ROOT,
    create: bool = True,
) -> Path:
    """Resolve a directory from env keys relative to ``base_dir``."""
    raw = env_str(env_key, *fallback_keys, default=default_name)
    path = Path(raw)
    resolved = path if path.is_absolute() else (base_dir / path).resolve()
    if create:
        resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def resolve_excel_path(raw_excel: str = "", *, base_dir: Path = SUITE_ROOT) -> Path:
    """Resolve the active Excel workbook path from an explicit value or EXCEL_PATH."""
    candidate_raw = (raw_excel or os.environ.get("EXCEL_PATH") or "").strip()
    if not candidate_raw:
        raise EnvConfigError(f"EXCEL_PATH is not set in {SHARED_ENV_FILE} or environment.")

    excel_path = Path(candidate_raw)
    if excel_path.is_absolute():
        return excel_path

    for root in (base_dir, base_dir.parent, base_dir.parent.parent):
        cand = (root / excel_path).resolve()
        if cand.exists():
            return cand
    return (base_dir / excel_path).resolve()


def active_excel_and_sheet(
    default_sheet: str,
    sheet_env_key: str = "",
    *,
    fallback_excel: str = "",
    base_dir: Path = SUITE_ROOT,
) -> tuple[str, str]:
    """Read active EXCEL_PATH and sheet name, honoring GUI/OS overrides first."""
    raw_excel = (os.environ.get("EXCEL_PATH") or fallback_excel or "").strip()
    excel_path = resolve_excel_path(raw_excel, base_dir=base_dir)
    sheet_keys = ("SHEET_NAME", sheet_env_key) if sheet_env_key else ("SHEET_NAME",)
    sheet_name = env_str(*sheet_keys, default=default_sheet)
    return str(excel_path), sheet_name


def require_env(
    name: str,
    hint: str = "",
    *,
    env_file: Path = SHARED_ENV_FILE,
    error_cls: type[RuntimeError] = EnvConfigError,
) -> str:
    """Require a non-empty environment variable or raise ``error_cls``."""
    value = env_str(name)
    if not value:
        detail = f" {hint}" if hint else ""
        raise error_cls(f"Set {name} in {env_file}{detail}, then run again.")
    return value


def shared_admin_credentials(
    *,
    user_keys: tuple[str, ...] = (),
    pass_keys: tuple[str, ...] = (),
) -> tuple[str, str]:
    """Resolve primary admin/manager credentials from suite keys or shared ADMIN_* / DMS_*."""
    username = env_str(*user_keys, "ADMIN_USERNAME", "DMS_USERNAME")
    password = env_secret(*pass_keys, "ADMIN_PASSWORD", "DMS_PASSWORD")
    return username, password


def shared_general_credentials(
    *,
    user_keys: tuple[str, ...] = (),
    pass_keys: tuple[str, ...] = (),
) -> tuple[str, str]:
    """Resolve general-user credentials from suite keys or shared GENERAL_*."""
    username = env_str(*user_keys, "GENERAL_USERNAME")
    password = env_secret(*pass_keys, "GENERAL_PASSWORD")
    return username, password
