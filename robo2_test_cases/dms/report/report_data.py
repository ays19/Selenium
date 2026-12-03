"""
Data-driven test data for the Robo2mation Report test suite.

Separation of concerns:
- .env           -> shared secrets & account credentials ONLY
- report_data.py -> search inputs, filter values, expected texts, and date ranges
                    (automatically validated & supplemented from live table rows)
"""
from __future__ import annotations

from datetime import date, timedelta

from report.report_config import (
    doc_type_candidates,
    env_int,
    env_str,
    general_username,
    manager_username,
)

# Usernames read once from .env (never duplicated in config)
GENERAL_USER = general_username()
MANAGER_USER = manager_username()

# Ordered document type candidates (prefers REPORT_DOC_TYPE, 'aa', and shared DOC_TYPE)
DOC_TYPE_CANDIDATES: list[str] = doc_type_candidates()
DEFAULT_DOC_TYPE: str = DOC_TYPE_CANDIDATES[0]

# Optional expected text for Core API Report access check (REP-TC014)
EXPECTED_API_TEXT: str = env_str("REPORT_EXPECTED_API_TEXT", default="")

# Optional expected text on Requested Downloads page
EXPECTED_DOWNLOAD_TEXT: str = env_str("REPORT_EXPECTED_DOWNLOAD_TEXT", default="")

# Rolling date range window (days back from today) for date-filter tests
DEFAULT_DATE_RANGE_DAYS: int = env_int("REPORT_DATE_RANGE_DAYS", default=30)

# Expected "other user" text when verifying "all" scope per role.
# ReportSession.verify_scope("all") also falls back to live other-user row detection
# so tests never fail simply because a specific username is not on page 1.
ROLE_EXPECTED_ALL_TEXT: dict[str, str] = {
    "core_report_manager": GENERAL_USER,
    "dms_report_manager": GENERAL_USER,
    "wf_related_process_user": MANAGER_USER,
    "wf_admin": GENERAL_USER or "admin",
    "wf_manager": GENERAL_USER or "admin",
}

# Shared fallback values by field label (validated against live table/dropdowns before use)
DEFAULT_FILTER_VALUES: dict[str, str] = {
    "Users Name": MANAGER_USER,
    "User": MANAGER_USER,
    "Users": MANAGER_USER,
    "All Users": MANAGER_USER,
    "Uploader": MANAGER_USER,
    "Initiator Name": MANAGER_USER,
    "Operations": "Login",
    "Operation": "Attach Document",
    "Document Type": DEFAULT_DOC_TYPE,
}

# Per-report search & filter test datasets.
# Dynamic or environment-varying fields (IP addresses, Document Name, Metafield,
# App Number, Project, Process, Department, Access/Owner Group) are left empty or
# validated against loaded table rows / selectpicker options so tests never fail on stale IDs.
REPORT_FILTERS: dict[str, dict] = {
    "core_login": {
        "filters": {"Users Name": MANAGER_USER, "IP Address": ""},
        "expected": "",
    },
    "core_activity": {
        "filters": {"Users Name": MANAGER_USER, "Operations": "Login"},
        "expected": "",
    },
    "core_api": {
        "filters": {
            "REQUEST URL": "/api/",
            "IP": "",
            "METHOD": "GET",
            "STATUS CODE": "200",
        },
        "expected": "",
    },
    "dms_activity_search": {
        "filters": {
            "User": MANAGER_USER,
            "Operation": "Attach Document",
            "Source IP": "",
        },
        "expected": "",
    },
    "dms_activity_filter": {
        "filters": {
            "All Operation": "Attach Document",
            "All Users": MANAGER_USER,
        },
        "expected": "",
    },
    "upload_record": {
        "filters": {"Uploader": MANAGER_USER, "Document Type": DEFAULT_DOC_TYPE},
        "expected": "",
    },
    "document_record": {
        "filters": {"Uploader": MANAGER_USER, "Document Type": DEFAULT_DOC_TYPE},
        "expected": "",
    },
    "archived_document_record": {
        # Document Name & Metafield are discovered dynamically from loaded archived rows
        "filters": {
            "Uploader": MANAGER_USER,
            "Document Type": DEFAULT_DOC_TYPE,
        },
        "expected": "",
    },
    "document_type": {
        # Access Group, Owner Group & Full Path are discovered/validated from loaded rows
        "filters": {
            "Document Type": DEFAULT_DOC_TYPE,
        },
        "expected": "",
    },
    "page_count": {
        "filters": {"Document Type": DEFAULT_DOC_TYPE},
        "expected": "",
    },
    "kpi_search": {
        "filters": {"User": MANAGER_USER},
        "expected": MANAGER_USER,
    },
    "kpi_filter": {
        # Department is validated/discovered from live selectpicker options
        "filters": {"User": MANAGER_USER, "Department": ""},
        "expected": "",
    },
    "task_activity": {
        "filters": {"User": MANAGER_USER},
        "expected": "",
    },
    "application_activity": {
        "filters": {"User": MANAGER_USER},
        "expected": "",
    },
    "workflow_activity": {
        # User, Operation, Source IP, and Process are validated/discovered from loaded rows
        "filters": {
            "User": "",
            "Operation": "",
            "Source IP": "",
        },
        "expected": "",
    },
    "custom_report": {
        "filters": {"User": ""},
        "expected": "",
    },
    "custom_report_filter": {
        "filters": {
            "Status": "Pending",
            "Initiator Name": MANAGER_USER,
        },
        "expected": "",
    },
    "auto_approval": {
        "filters": {"User": ""},
        "expected": "",
    },
}


def get_date_range(days_back: int = DEFAULT_DATE_RANGE_DAYS) -> tuple[str, str]:
    """Return a rolling (date_from, date_to) pair in DD-MM-YYYY format."""
    today = date.today()
    start = today - timedelta(days=days_back)
    return start.strftime("%d-%m-%Y"), today.strftime("%d-%m-%Y")


def expected_scope_texts(role_key: str) -> tuple[str, str]:
    """Return (own_text, other_text) for verifying role-based data visibility."""
    role = role_key.strip().lower()
    own_text = GENERAL_USER
    other_text = ROLE_EXPECTED_ALL_TEXT.get(role, MANAGER_USER)
    return own_text, other_text


def get_filter_data(report_key: str, labels: list[str]) -> tuple[dict[str, str], str]:
    """Return (configured_filters_dict, expected_result_text) for a report."""
    entry = REPORT_FILTERS.get(report_key, {})
    specific = entry.get("filters", {})

    resolved: dict[str, str] = {}
    for label in labels:
        raw = specific[label] if label in specific else DEFAULT_FILTER_VALUES.get(label)
        value = (raw or "").strip()
        if value:
            resolved[label] = value

    expected = (entry.get("expected") or "").strip()
    return resolved, expected
