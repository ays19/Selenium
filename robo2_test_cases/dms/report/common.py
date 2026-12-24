"""
Core POM + Data-Driven + Allure + Batched-Excel test harness for the Report test suite.

Architecture (strictly no pytest):
- pages/             -> Fast Selenium Page Objects (LoginPage, ReportPage, RequestedDownloadsPage)
- report_config.py   -> Loads credentials & runtime settings from shared .env
- report_data.py     -> Data-driven search/filter inputs, expected texts, and rolling date range
- allure_reporter.py -> Allure 2 step logging and attachments
- common.py          -> ReportSession facade, persistent RunnerContext, browser factory, and batched Excel I/O
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime
import os
from pathlib import Path
import sys
import threading
import time
import traceback
from typing import Callable, Sequence
import xml.etree.ElementTree as ET
import zipfile

# Ensure `report/` precedes `PROJECT_ROOT` on sys.path so `import common` resolves here
REPORT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = REPORT_DIR.parent
for _p in (str(PROJECT_ROOT), str(REPORT_DIR)):
    while _p in sys.path:
        sys.path.remove(_p)
    sys.path.insert(0, _p)

import openpyxl  # noqa: E402
from selenium import webdriver  # noqa: E402
from selenium.common.exceptions import (  # noqa: E402
    NoAlertPresentException,
    NoSuchElementException,
    StaleElementReferenceException,
    WebDriverException,
)
from selenium.webdriver.chrome.options import Options  # noqa: E402
from selenium.webdriver.remote.webdriver import WebDriver  # noqa: E402
from selenium.webdriver.support.ui import WebDriverWait  # noqa: E402

from report.allure_reporter import AllureReporter, AttachmentType, uuid4  # noqa: E402
from report.pages.base_page import POLL_INTERVAL  # noqa: E402
from report.pages.login_page import LoginError, LoginPage  # noqa: E402
from report.pages.report_page import ReportPage  # noqa: E402
from report.pages.requested_downloads_page import RequestedDownloadsPage  # noqa: E402
from report.report_config import (  # noqa: E402
    ALLURE_RESULTS_DIR,
    BASE_URL,
    DOWNLOAD_DIR as _DOWNLOAD_DIR_PATH,
    EVIDENCE_HEADER,
    EVIDENCE_LINK,
    HEADER_ROW,
    MANAGER_ROLES,
    REQUESTED_DOWNLOAD_URL,
    SCREENSHOT_DIR as _SCREENSHOT_DIR_PATH,
    SHEET_NAME,
    TESTER_NAME,
    ReportConfigError,
    active_download_dir,
    active_excel_and_sheet as _config_active_excel_and_sheet,
    date_selectors,
    get_profile,
    is_headless,
    is_same_as_manager,
    page_load_strategy,
    table_selector,
)
from report.report_data import (  # noqa: E402
    DEFAULT_DATE_RANGE_DAYS,
    DEFAULT_DOC_TYPE,
    DOC_TYPE_CANDIDATES,
    EXPECTED_DOWNLOAD_TEXT,
    expected_scope_texts,
    get_date_range,
    get_filter_data,
)

# =============================================================================
# 1. Runtime Paths, Exceptions & Thread-Local Runner Context
# =============================================================================

SCREENSHOT_DIR: str = str(_SCREENSHOT_DIR_PATH)
DOWNLOAD_DIR: str = str(_DOWNLOAD_DIR_PATH)

_LAST_SAVED_SHOTS: dict[str, list[str]] = {}
_SHOTS_LOCK = threading.Lock()
_THREAD_LOCAL = threading.local()


class SetupError(RuntimeError):
    """Raised when browser startup, Excel setup, or login fails."""


class BlockedTest(RuntimeError):
    """Raised when required test data or distinct role credentials are missing."""


@dataclass
class TestOutcome:
    """Structured result of a single report test execution."""

    test_case_id: str
    status: str  # 'passed' | 'failed' | 'broken' | 'skipped'
    excel_status: str  # 'Pass' | 'Fail' | 'Blocked'
    actual: str
    shot_paths: list[str] = field(default_factory=list)


@dataclass
class RunnerContext:
    """In-process execution context used by run_all.py for session reuse & batched Excel I/O."""

    shared_session: ReportSession | None = None
    defer_excel: bool = False
    skip_excel_check: bool = False
    raise_exit: bool = True
    last_outcome: TestOutcome | None = None


def get_runner_context() -> RunnerContext | None:
    return getattr(_THREAD_LOCAL, "ctx", None)


def set_runner_context(ctx: RunnerContext | None) -> None:
    _THREAD_LOCAL.ctx = ctx


# =============================================================================
# 2. High-Level POM + Allure Test Session (used by repXXX_*.py scripts)
# =============================================================================

class ReportSession:
    """High-level facade combining Page Objects, test data, and Allure steps."""

    def __init__(
        self,
        driver: WebDriver,
        wait: WebDriverWait,
        reporter: AllureReporter,
        download_dir: Path | None = None,
    ):
        self.driver = driver
        self.wait = wait
        self.reporter = reporter
        self.download_dir = Path(download_dir).resolve() if download_dir else active_download_dir()
        self.login_page = LoginPage(driver, wait, BASE_URL, reporter)
        self.report_page = ReportPage(driver, wait, table_selector=table_selector())
        self.downloads_page = RequestedDownloadsPage(driver, wait)
        self._logged_in = False
        self.current_role = ""
        self.current_username = ""
        self.main_tab = driver.window_handles[0] if driver.window_handles else ""

    def bind_reporter(self, reporter: AllureReporter) -> None:
        """Attach a fresh per-test AllureReporter when reusing a persistent browser session."""
        self.reporter = reporter
        self.login_page.reporter = reporter

    def is_driver_alive(self) -> bool:
        try:
            _ = self.driver.window_handles
            return True
        except Exception:
            return False

    def reset_for_next_test(self) -> None:
        """Dismiss stray alerts and close extra tabs before reusing this session."""
        try:
            self.driver.switch_to.alert.dismiss()
        except (NoAlertPresentException, WebDriverException):
            pass

        try:
            handles = list(self.driver.window_handles)
            if len(handles) > 1:
                keep = self.main_tab if self.main_tab in handles else handles[0]
                for h in handles:
                    if h != keep:
                        self.driver.switch_to.window(h)
                        self.driver.close()
                self.driver.switch_to.window(keep)
                self.main_tab = keep
            elif handles:
                self.main_tab = handles[0]
        except WebDriverException:
            pass
        self.report_page._verified_accessible_url = ""

    def step(self, title: str):
        return self.reporter.step(title)

    def _require_non_manager_account(self, role_key: str) -> None:
        role = (role_key or self.current_role).strip().lower()
        if role not in MANAGER_ROLES and is_same_as_manager(self.current_username):
            raise BlockedTest(
                f"Role '{role}' resolved to manager account '{self.current_username}'. "
                f"Configure a distinct non-manager GENERAL_USERNAME / GENERAL_PASSWORD in .env."
            )

    def login_as_role(self, role_key: str) -> str:
        profile = get_profile(role_key)
        if self._logged_in and self.current_username.casefold() == profile.username.casefold():
            # Verify session wasn't invalidated server-side; skip redundant logout/login
            cur_url = ""
            try:
                cur_url = (self.driver.current_url or "").casefold()
            except WebDriverException:
                cur_url = ""
            on_login_screen = "/login" in cur_url and "report" not in cur_url
            if not on_login_screen:
                self.current_role = role_key
                return profile.username
            self._logged_in = False

        if self._logged_in:
            self.login_page.switch_user(profile.username, profile.password)
        else:
            self.login_page.login_as(profile.username, profile.password)
            self._logged_in = True
        self.current_role = role_key
        self.current_username = profile.username
        if self.driver.window_handles:
            self.main_tab = self.driver.window_handles[0]
        return profile.username

    def open_report(self, route: str, check_accessible: bool = True) -> None:
        with self.step(f"Open report page ({route})"):
            self.report_page.open(BASE_URL, route)
            if check_accessible:
                self.report_page.assert_accessible()

    def open_custom_report(
        self,
        route: str,
        report_name: str = "",
        check_accessible: bool = True,
    ) -> str:
        self.open_report(route, check_accessible=False)
        with self.step(f"Open custom report card ({report_name or 'first available'})"):
            opened_name = self.report_page.open_custom_report(report_name)
            if check_accessible:
                self.report_page.assert_accessible()
        return opened_name

    def select_document_type(self, doc_type: str = "", prefer_rows: bool = True) -> str:
        target = (doc_type or DEFAULT_DOC_TYPE).strip()
        if not target and not DOC_TYPE_CANDIDATES:
            raise BlockedTest("DEFAULT_DOC_TYPE is not set in report_data.py.")
        with self.step(f"Select Document Type (preferred: '{target or DOC_TYPE_CANDIDATES[0]}')"):
            chosen = self.report_page.select_document_type(
                target,
                candidates=DOC_TYPE_CANDIDATES,
                prefer_rows=prefer_rows,
            )
        return chosen

    def ensure_rows_for_export(self) -> None:
        """Select a Document Type automatically when a DMS report requires one to load rows."""
        if self.report_page.has_document_type_selector() and self.report_page.row_count() == 0:
            self.select_document_type(prefer_rows=True)

    def verify_has_rows(self, context: str = "") -> str:
        label = context or f"role '{self.current_role}'"
        with self.step(f"Verify report rows are loaded for {label}"):
            count = self.report_page.assert_has_rows(label)
        return f"Role '{self.current_role}': report loaded with {count} row(s)."

    def verify_document_type_rows(self, doc_type: str = "", verify_text: bool = False) -> str:
        chosen = self.select_document_type(doc_type, prefer_rows=True)
        with self.step(f"Verify filtered rows for Document Type '{chosen}'"):
            count = self.report_page.assert_has_rows(f"doc-type '{chosen}'")
            if verify_text:
                headers, _rows = self.report_page.read_table_data(max_rows=5)
                if self.report_page._find_column_index(headers, "Document Type") is not None:
                    self.report_page._assert_rows_match_value("Document Type", chosen, strict_column=True)
                else:
                    leaf = chosen.strip("/").split("/")[-1].strip() or chosen
                    self.report_page.assert_table_contains(leaf, "Document Type filtered result")
        return (
            f"Role '{self.current_role}': verified Document Type '{chosen}' "
            f"({count} row(s) visible)."
        )

    def verify_columns(self, expected_columns: list[str]) -> str:
        with self.step(f"Verify report columns: {', '.join(expected_columns)}"):
            self.report_page.assert_headers_present(expected_columns)
        return f"Verified columns: {', '.join(expected_columns)}."

    def verify_scope(self, visibility: str, role_key: str = "") -> str:
        role = (role_key or self.current_role).strip().lower()
        with self.step(f"Verify report visibility scope: '{visibility}'"):
            if visibility == "denied":
                self._require_non_manager_account(role)
                self.report_page.assert_denied()
                return f"Role '{role}': access denied as expected."

            self.report_page.assert_accessible()
            if visibility == "accessible":
                return f"Role '{role}': report is accessible and loaded."

            own_text, other_text = expected_scope_texts(role)

            if visibility == "own":
                self._require_non_manager_account(role)
                own_text = (self.current_username or own_text).strip()
                if not own_text or not other_text:
                    raise BlockedTest(
                        "Set GENERAL_USERNAME and ADMIN_USERNAME (or REPORT_USERNAME / REPORT_MANAGER_USERNAME) in .env."
                    )
                self.report_page.assert_table_contains_user(own_text, "own-scope record")
                self.report_page.assert_table_not_contains(
                    other_text, "another user's record", allow_with_text=own_text
                )
                self.report_page.assert_only_own_user_rows(own_text)
                return f"Role '{role}': sees own record ('{own_text}') and no other user's records."

            if visibility == "all":
                current_user = (self.current_username or get_profile(role).username).strip()
                if other_text and other_text.casefold() != current_user.casefold():
                    try:
                        self.report_page.assert_table_contains_user(
                            other_text, "all-users record", timeout=2.5
                        )
                        return f"Role '{role}': verified all-users record ('{other_text}')."
                    except AssertionError:
                        pass

                # Fallback: verify any visible row belongs to another user (or multi-user dropdown exists)
                other_found = self.report_page.assert_has_other_user_record(current_user)
                return f"Role '{role}': verified all-users scope (another user's record '{other_found}' visible)."

            return f"Role '{role}': report access verified."

    def verify_other_user_visible(self, own_username: str = "") -> str:
        """Verify at least one visible row belongs to a user other than the logged-in user."""
        current_user = (own_username or get_profile(self.current_role).username).strip()
        with self.step(f"Verify records from another user (besides '{current_user}') are visible"):
            other_user = self.report_page.assert_has_other_user_record(current_user)
        return (
            f"Role '{self.current_role}': verified another user's record "
            f"('{other_user}') is visible for '{current_user}'."
        )

    def verify_related_process_scope(
        self,
        route: str,
        role_key: str = "wf_related_process_user",
        require_own_record: bool = False,
        check_restricted_vs_admin: bool = True,
    ) -> str:
        """
        Verify a 'Related Process Information' user sees other users' rows from their
        assigned process(es) while remaining restricted compared to wf_admin's all-process total.
        """
        rel_profile = get_profile(role_key)
        admin_profile = get_profile("wf_admin")
        if rel_profile.username.strip().casefold() == admin_profile.username.strip().casefold():
            raise BlockedTest(
                f"Role '{role_key}' resolved to admin account '{rel_profile.username}'. "
                f"Set REPORT_PROFILE_{role_key.upper()}_USERNAME / PASSWORD in .env."
            )

        admin_total = 0
        if check_restricted_vs_admin:
            self.login_as_role("wf_admin")
            self.open_report(route)
            admin_total = self.report_page.total_items_count()
            if admin_total == 0:
                raise AssertionError("Expected wf_admin baseline rows > 0, got 0.")

        username = self.login_as_role(role_key)
        self.open_report(route)
        if require_own_record:
            with self.step(f"Verify own activity record for '{username}' is visible"):
                self.report_page.assert_table_contains(username, "own activity record")

        other_user = self.report_page.assert_has_other_user_record(username)
        rel_total = self.report_page.total_items_count()
        if check_restricted_vs_admin and rel_total >= admin_total:
            raise AssertionError(
                f"Expected restricted assigned-process scope for '{username}' ({role_key}), "
                f"but saw {rel_total} total item(s) vs wf_admin's {admin_total} (unassigned processes may be leaked)."
            )

        scope_note = (
            f" ({rel_total} item(s) vs wf_admin's {admin_total})"
            if check_restricted_vs_admin
            else f" ({rel_total} item(s))"
        )
        own_note = f" + own record '{username}'" if require_own_record else ""
        return (
            f"Role '{role_key}' ('{username}'): sees assigned-process record for '{other_user}'"
            f"{own_note}{scope_note}."
        )

    def verify_user_dropdown_scope(self, visibility: str) -> str:
        """Verify scope on reports where the user filter is a dropdown instead of a table column."""
        with self.step(f"Verify user dropdown visibility scope: '{visibility}'"):
            if visibility == "own":
                self._require_non_manager_account(self.current_role)
            count = self.report_page.assert_has_rows(f"role '{self.current_role}'")
            dropdown_text = self.report_page.user_dropdown_options_text()
            page_text = self.report_page.body_text().casefold()
            own_text, other_text = expected_scope_texts(self.current_role)

            user_options = self.report_page.user_dropdown_options(search_term=other_text or "")
            if visibility == "own":
                own_text = (self.current_username or own_text).strip()
                own_found = any(
                    ReportPage._cell_matches_username(opt, own_text) for opt in user_options
                ) or ReportPage._cell_matches_username(page_text, own_text)
                if not own_found:
                    raise AssertionError(f"Expected own user '{own_text}' on the report.")
                foreign_opts = [
                    opt for opt in user_options
                    if opt.strip() and not ReportPage._cell_matches_username(opt, own_text)
                ]
                if foreign_opts:
                    raise AssertionError(
                        f"Unexpected other user option(s) {foreign_opts[:3]} were accessible to '{self.current_role}'."
                    )
                if other_text and (
                    any(ReportPage._cell_matches_username(opt, other_text) for opt in user_options)
                    or ReportPage._cell_matches_username(page_text, other_text)
                ):
                    raise AssertionError(
                        f"Unexpected other user '{other_text}' was accessible to '{self.current_role}'."
                    )
                return (
                    f"Role '{self.current_role}': sees only own records for '{own_text}' "
                    f"({count} row(s)) and cannot access other users."
                )

            current_user = (self.current_username or get_profile(self.current_role).username).strip()
            other_opts = [
                opt for opt in user_options
                if opt.strip() and not ReportPage._cell_matches_username(opt, current_user)
            ]
            if other_text and any(ReportPage._cell_matches_username(opt, other_text) for opt in other_opts):
                return (
                    f"Role '{self.current_role}': accessed report ({count} row(s)) "
                    f"with all-users selector including '{other_text}' ({len(user_options)} users)."
                )
            if other_opts:
                return (
                    f"Role '{self.current_role}': accessed report ({count} row(s)) "
                    f"with multi-user dropdown ({len(user_options)} users, e.g. '{other_opts[0]}')."
                )
            raise AssertionError(
                f"Expected another user besides '{current_user}' in user dropdown for '{self.current_role}', "
                f"found {len(user_options)} option(s): {user_options}."
            )

    def filter_by_user(self, username: str = "") -> str:
        """Select a non-current user from the report's user dropdown and verify rows actually update."""
        _own, other = expected_scope_texts(self.current_role)
        # Prefer a non-current user first (e.g. general user 'ahsan') so filtering changes the baseline row set
        candidates = [u.strip() for u in (username, other, _own, self.current_username) if u and u.strip()]
        if not candidates:
            raise BlockedTest("No target username available for user filter.")

        before_total = self.report_page.total_items_count()
        before_headers, before_rows = self.report_page.read_table_data(max_rows=25)

        last_err: Exception | None = None
        for target in dict.fromkeys(candidates):
            try:
                with self.step(f"Filter report by user '{target}'"):
                    selected = self.report_page.select_user_from_dropdown(target)
                    count = self.report_page.assert_has_rows(f"user '{selected}'")
                    after_total = self.report_page.total_items_count()
                    after_headers, after_rows = self.report_page.read_table_data(max_rows=25)
                    if self.report_page._find_column_index(after_headers, "User") is not None:
                        self.report_page._assert_rows_match_value("User", target, strict_column=True)
                        return f"Filtered by user '{selected}' ({count} row(s) visible, all matching)."
                    if before_total == 0 or after_total != before_total or after_rows != before_rows:
                        return (
                            f"Filtered by user '{selected}' ({count} row(s) visible; "
                            f"baseline was {before_total})."
                        )
                    last_err = AssertionError(
                        f"Selecting user '{selected}' did not change table rows "
                        f"(still {after_total} item(s), identical to baseline {before_total})."
                    )
            except (LookupError, AssertionError) as exc:
                last_err = exc
                continue
        if last_err:
            raise last_err
        raise BlockedTest("Could not filter report by any configured user.")

    def search_or_filter(
        self,
        labels: list[str],
        report_key: str = "",
        expected_text: str = "",
        optional_labels: Sequence[str] = (),
        fallback_map: dict[str, str] | None = None,
        search_mode: str = "auto",
    ) -> str:
        """Apply data-driven + live-validated search/filter values and strictly verify matching rows."""
        active_labels = self.report_page.resolve_available_labels(
            labels,
            optional_labels=set(optional_labels),
            fallback_map=fallback_map,
        )
        configured, data_expected = get_filter_data(report_key, active_labels)
        validated = self.report_page.validate_or_discover_filters(active_labels, configured)

        still_missing = [lbl for lbl in active_labels if lbl not in validated]
        if still_missing:
            raise BlockedTest(
                f"Missing filter values for {still_missing} (table may be empty). "
                f"Add values to REPORT_FILTERS['{report_key}'] in report_data.py."
            )

        ordered_filters = {lbl: validated[lbl] for lbl in active_labels}
        expected_row = (expected_text or data_expected).strip()

        with self.step(f"Search/Filter report ({search_mode}) by: {', '.join(active_labels)}"):
            applied = self.report_page.apply_label_filters(
                ordered_filters, expected_row, search_mode=search_mode
            )
        summary_pairs = ", ".join(f"{k}='{v}'" for k, v in (applied or ordered_filters).items())
        return f"Searched/Filtered by {summary_pairs} and verified all visible rows match."

    def filter_by_date(
        self,
        days_back: int = DEFAULT_DATE_RANGE_DAYS,
        expected_text: str = "",
    ) -> str:
        """Apply a rolling date range and verify visible table dates fall within the range."""
        date_from, date_to = get_date_range(days_back)
        from_sel, to_sel = date_selectors()

        if not self.report_page.has_date_range_input(from_sel, to_sel):
            raise BlockedTest(
                f"Date range filter is not available on '{self.report_page._requested_route}' in ECM V6."
            )

        with self.step(f"Filter by date range ({date_from} to {date_to})"):
            eff_from, eff_to, note = self.report_page.apply_date_range(
                date_from,
                date_to,
                expected_text=expected_text,
                from_selector=from_sel,
                to_selector=to_sel,
            )
        return f"Applied date range ({eff_from} to {eff_to}) and verified results ({note})."

    def sort_by(self, columns: list[str]) -> str:
        with self.step(f"Sort report columns: {', '.join(columns)}"):
            self.report_page.sort_columns(columns)
        return f"Verified sorting on columns: {', '.join(columns)}."

    @staticmethod
    def _verify_downloaded_file(file_path: Path) -> int:
        """Verify downloaded export file exists, is non-empty, and has valid format bytes."""
        deadline = time.monotonic() + 3.0
        size = 0
        while True:
            if file_path.is_file():
                size = file_path.stat().st_size
                if size > 0:
                    break
            if time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        if not file_path.is_file() or size <= 0:
            raise AssertionError(f"Downloaded export file '{file_path.name}' is empty (0 bytes).")
        ext = file_path.suffix.lower()
        if ext == ".xlsx":
            with open(file_path, "rb") as fh:
                magic = fh.read(2)
            if magic != b"PK":
                raise AssertionError(
                    f"Downloaded Excel file '{file_path.name}' is not a valid .xlsx archive ({size} bytes)."
                )
            try:
                with zipfile.ZipFile(file_path, "r") as zf:
                    bad = zf.testzip()
                    if bad is not None:
                        raise AssertionError(
                            f"Downloaded Excel file '{file_path.name}' is a corrupt zip archive (bad member: {bad})."
                        )
                    sheets = [n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")]
                    if not sheets:
                        raise AssertionError(f"Downloaded Excel file '{file_path.name}' contains no worksheet XML.")
                    root = ET.fromstring(zf.read(sheets[0]))
                    row_count = sum(1 for el in root.iter() if el.tag.endswith("}row") or el.tag == "row")
                    if row_count < 2:
                        raise AssertionError(
                            f"Downloaded Excel file '{file_path.name}' has only {row_count} row(s) (expected header + data)."
                        )
            except zipfile.BadZipFile as exc:
                raise AssertionError(
                    f"Downloaded Excel file '{file_path.name}' is not a valid .xlsx zip: {exc}"
                ) from exc
        elif ext == ".csv":
            with open(file_path, "rb") as fh:
                sample = fh.read(512).strip()
            if not sample:
                raise AssertionError(f"Downloaded CSV file '{file_path.name}' contains only whitespace.")
            low_head = sample[:64].lower()
            if low_head.startswith((b"<!doctype", b"<html", b"<?xml")):
                raise AssertionError(
                    f"Downloaded CSV file '{file_path.name}' contains HTML/XML error markup instead of CSV data."
                )
            with open(file_path, "r", encoding="utf-8-sig", errors="replace", newline="") as fh:
                reader = csv.reader(fh)
                non_empty_rows = [r for _, r in zip(range(50), reader) if any((c or "").strip() for c in r)]
            if len(non_empty_rows) < 2:
                raise AssertionError(
                    f"Downloaded CSV file '{file_path.name}' has only {len(non_empty_rows)} non-empty row(s) (expected header + data)."
                )
        return size

    def export(
        self,
        actions: list[str],
        page_sizes: Sequence[str] = (),
        requested_download: bool = False,
        mode: str = "auto",
        optional_actions: Sequence[str] = (),
        download_from_queue: bool = False,
    ) -> str:
        """
        Execute Copy / CSV / Excel / Print export actions with real verification.

        ``mode``:
        - ``"auto"``     -> direct download or queued Requested Downloads (diffs before/after if queued)
        - ``"frontend"`` -> targets client-side export controls and requires non-empty direct file download
        - ``"backend"``  -> targets backend export controls and verifies a BRAND-NEW Requested Downloads entry
        """
        self.ensure_rows_for_export()
        if mode == "frontend":
            with self.step("Ensure filtered dataset is <= 99 items for direct front-end download"):
                narrowed = self.report_page.narrow_to_frontend_limit(max_items=99)
                if narrowed <= 0 or narrowed > 99:
                    raise BlockedTest(
                        f"Could not narrow report dataset into 1..99 rows for front-end export (got {narrowed})."
                    )

        download_dir = self.download_dir
        download_dir.mkdir(parents=True, exist_ok=True)

        if page_sizes:
            with self.step(f"Verify page sizes: {', '.join(page_sizes)}"):
                for size in page_sizes:
                    self.report_page.choose_page_size(size.strip())
                # Restore smallest requested page size before exporting so Copy/CSV/Excel is fast
                if len(page_sizes) > 1 and page_sizes[-1].strip() != page_sizes[0].strip():
                    self.report_page.choose_page_size(page_sizes[0].strip())

        effective_actions = list(actions)
        for opt_act in optional_actions:
            if opt_act not in effective_actions and self.report_page.has_export_action(opt_act):
                effective_actions.append(opt_act)

        allow_queued = mode != "frontend"
        # Snapshot Requested Downloads via same-origin fetch BEFORE exporting so stale rows can NEVER false-pass
        before_req_snapshot: set[str] | None = None
        if allow_queued and any(a.casefold() in {"csv", "excel"} for a in effective_actions):
            before_req_snapshot = self.downloads_page.snapshot_existing(REQUESTED_DOWNLOAD_URL)

        downloaded: list[tuple[Path, int]] = []
        queued_download = False

        with self.step(f"Execute export actions ({mode}): {', '.join(effective_actions)}"):
            for action in effective_actions:
                before = {p.name for p in download_dir.glob("*") if p.is_file()}
                act_low = action.casefold()
                if act_low == "print":
                    self.driver.execute_script(
                        "window.__reportPrintCalled=false; "
                        "window.print=function(){window.__reportPrintCalled=true;};"
                    )
                elif act_low == "copy":
                    self.driver.execute_script(
                        "window.__reportCopyDetected=false;"
                        "if (!window.__origExecCmd) { window.__origExecCmd = document.execCommand.bind(document); }"
                        "document.execCommand = function(cmd) {"
                        "  if (String(cmd || '').toLowerCase() === 'copy') window.__reportCopyDetected = true;"
                        "  return window.__origExecCmd.apply(document, arguments);"
                        "};"
                        "if (navigator.clipboard && navigator.clipboard.writeText && !navigator.clipboard.__wrapped) {"
                        "  var _origWrite = navigator.clipboard.writeText.bind(navigator.clipboard);"
                        "  navigator.clipboard.writeText = function() {"
                        "    window.__reportCopyDetected = true;"
                        "    return _origWrite.apply(navigator.clipboard, arguments);"
                        "  };"
                        "  navigator.clipboard.__wrapped = true;"
                        "}"
                    )

                self.report_page.click_action(
                    action,
                    mode=mode,
                    select_row=(mode == "auto" and act_low in {"copy", "print"}),
                )

                if act_low in {"csv", "excel"}:
                    ext = ".csv" if act_low == "csv" else ".xlsx"
                    wait_secs = 10 if (requested_download or mode == "backend") else 25
                    try:
                        file_path = self.report_page.wait_for_download(
                            download_dir,
                            before,
                            ext,
                            timeout=wait_secs,
                            allow_queued=allow_queued,
                        )
                        if file_path is None:
                            queued_download = True
                        else:
                            size = self._verify_downloaded_file(file_path)
                            downloaded.append((file_path, size))
                    except TimeoutError:
                        if requested_download or mode == "backend":
                            queued_download = True
                        else:
                            raise
                elif act_low == "print":
                    self.report_page.fast_wait(6).until(
                        lambda d: bool(d.execute_script("return window.__reportPrintCalled === true"))
                    )
                elif act_low == "copy":
                    def _copy_confirmed(d) -> bool:
                        return bool(
                            d.execute_script(
                                "if (window.__reportCopyDetected) return true;"
                                "var info = document.querySelector('#datatables_buttons_info, .dt-button-info');"
                                "if (info && info.getClientRects().length) return true;"
                                "var toasts = document.querySelectorAll('[data-notify], .toast, .alert, .ant-message');"
                                "for (var i = 0; i < toasts.length; i++) {"
                                "  if (!toasts[i].getClientRects().length) continue;"
                                "  var t = (toasts[i].textContent || '').toLowerCase();"
                                "  if (t.indexOf('copi') !== -1 || t.indexOf('clipboard') !== -1) return true;"
                                "}"
                                "return false;"
                            )
                        )

                    try:
                        self.report_page.fast_wait(4).until(_copy_confirmed)
                    except Exception as exc:
                        raise AssertionError(
                            "Clicking 'Copy' did not invoke clipboard copy or display a copy confirmation."
                        ) from exc

        # Verify a BRAND-NEW entry in Requested Downloads when backend/queued export was used
        verify_requested = (mode == "backend") or queued_download or (requested_download and not downloaded)
        req_entry_text = ""
        if verify_requested:
            with self.step("Verify NEW entry in Requested Downloads page"):
                new_entry = self.downloads_page.wait_for_new_download_entry(
                    REQUESTED_DOWNLOAD_URL,
                    before_snapshot=before_req_snapshot,
                    expected_text=EXPECTED_DOWNLOAD_TEXT,
                    timeout=45.0,
                )
                req_entry_text = str(new_entry.get("text") or "New Requested Download")
                if download_from_queue:
                    with self.step("Download generated report file from Requested Downloads"):
                        q_path = self.downloads_page.download_entry(new_entry, download_dir, timeout=30.0)
                        q_size = self._verify_downloaded_file(q_path)
                        downloaded.append((q_path, q_size))

        downloaded_labels = [f"{p.name} ({sz} B)" for p, sz in downloaded]
        # Clean up temporary exported report files from worker download dir after verifying size > 0
        for fp, _sz in downloaded:
            try:
                if fp.is_file() and fp.parent.resolve() == download_dir.resolve():
                    fp.unlink(missing_ok=True)
            except OSError:
                pass

        files_info = f" Downloaded: {', '.join(downloaded_labels)}." if downloaded_labels else ""
        req_info = f" Verified NEW Requested Download ({req_entry_text[:70]})." if verify_requested else ""
        return f"Completed export actions ({', '.join(effective_actions)}).{files_info}{req_info}"


# =============================================================================
# 3. Browser, Screenshot & Allure Utilities
# =============================================================================

def create_allure_reporter() -> AllureReporter:
    return AllureReporter(ALLURE_RESULTS_DIR)


def start_browser(
    timeout: int = 15,
    download_dir: str | Path | None = None,
) -> tuple[WebDriver, WebDriverWait]:
    dl_dir = Path(download_dir).resolve() if download_dir else active_download_dir()
    dl_dir.mkdir(parents=True, exist_ok=True)

    options = Options()
    options.page_load_strategy = page_load_strategy()
    options.add_experimental_option(
        "prefs",
        {
            "download.default_directory": str(dl_dir),
            "download.prompt_for_download": False,
            "download.directory_upgrade": True,
            "profile.default_content_setting_values.automatic_downloads": 1,
            "safebrowsing.enabled": False,
            "credentials_enable_service": False,
            "profile.password_manager_enabled": False,
            "profile.password_manager_leak_detection": False,
        },
    )
    options.add_argument("--disable-extensions")
    options.add_argument("--disable-background-networking")
    options.add_argument("--disable-sync")
    options.add_argument("--disable-default-apps")
    options.add_argument("--no-first-run")
    options.add_argument("--disable-notifications")
    options.add_argument("--disable-popup-blocking")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-renderer-backgrounding")
    options.add_argument("--disable-background-timer-throttling")

    if is_headless():
        options.add_argument("--headless=new")
        options.add_argument("--window-size=1920,1080")
        options.add_argument("--disable-gpu")

    driver = webdriver.Chrome(options=options)
    if not is_headless():
        driver.maximize_window()

    wait = WebDriverWait(
        driver,
        timeout,
        poll_frequency=POLL_INTERVAL,
        ignored_exceptions=(NoSuchElementException, StaleElementReferenceException),
    )
    return driver, wait


def save_shot(
    driver: WebDriver,
    test_case_id: str,
    slug: str,
    result: str,
    reporter: AllureReporter | None = None,
) -> str:
    tc_id = str(test_case_id).strip()
    tc_folder = Path(SCREENSHOT_DIR).resolve() / tc_id
    tc_folder.mkdir(parents=True, exist_ok=True)

    file_path = (tc_folder / f"{tc_id}_{slug}_{result}.png").resolve()
    driver.save_screenshot(str(file_path))
    with _SHOTS_LOCK:
        _LAST_SAVED_SHOTS.setdefault(tc_id, []).append(str(file_path))
    print(f"   [Screenshot saved]: {file_path}")

    if reporter and reporter.test_uuid:
        reporter.attach_file(
            file_path,
            name=f"{tc_id} ({result}) Screenshot",
            attachment_type=AttachmentType.PNG,
        )
    return str(file_path)


def attach_failure_diagnostics(
    driver: WebDriver | None,
    tb_text: str = "",
    reporter: AllureReporter | None = None,
) -> None:
    if not (reporter and reporter.test_uuid):
        return
    if driver:
        try:
            reporter.lifecycle.attach_data(
                uuid4(),
                driver.page_source,
                name="Failure Page DOM (HTML)",
                attachment_type=AttachmentType.HTML,
                parent_uuid=reporter.test_uuid,
            )
        except Exception:
            pass
    if tb_text:
        reporter.attach_text(tb_text, "Python Traceback")


def short(error: BaseException) -> str:
    lines = str(error).splitlines()
    first = lines[0].strip()[:140] if lines else ""
    if not first or first.lower() in ("message:", "message"):
        try:
            frames = [
                f for f in traceback.extract_tb(error.__traceback__)
                if "site-packages" not in f.filename
                and f.name not in ("run_report_test", "<module>", "<lambda>")
            ]
            if frames:
                chain = " > ".join(f.name for f in frames)
                first = f"happened in {chain} (line {frames[-1].lineno})"
        except Exception:
            pass
    return f"{type(error).__name__}: {first}"


# =============================================================================
# 4. Excel Pre-Flight Validation & Batched Result Reporting
# =============================================================================

def _active_excel_and_sheet() -> tuple[str, str]:
    try:
        return _config_active_excel_and_sheet()
    except ReportConfigError as exc:
        raise SystemExit(str(exc)) from exc


def _extract_columns(ws) -> dict[str, int | None]:
    headers: dict[int, str] = {}
    for h_row in (HEADER_ROW, 1, 2, 3, 5):
        for col in range(1, ws.max_column + 1):
            text = str(ws.cell(h_row, col).value or "").strip().lower()
            if text:
                headers[col] = text
        if any("status" in t or "actual" in t for t in headers.values()):
            break
        headers.clear()

    def _col_of(*keywords: str) -> int | None:
        for kw in keywords:
            for col, text in headers.items():
                if kw in text:
                    return col
        return None

    return {
        "actual": _col_of("actual"),
        "status": _col_of("status"),
        "evidence": _col_of(EVIDENCE_HEADER, "remark", "evidence", "screenshot", "screen shot"),
        "date": _col_of("date"),
        "tester": _col_of("tester"),
    }


def _find_row_and_columns(ws, test_case_id: str) -> tuple[int | None, dict[str, int | None]]:
    columns = _extract_columns(ws)
    target_id = str(test_case_id).strip().lower()
    target_row = next(
        (
            r for r in range(1, ws.max_row + 1)
            if str(ws.cell(r, 1).value or "").strip().lower() == target_id
        ),
        None,
    )
    return target_row, columns


def _resolve_latest_screenshot(
    test_case_id: str, shot_paths: Sequence[str] | None = None
) -> str | None:
    tc_id = str(test_case_id).strip()
    if shot_paths is not None:
        # Caller explicitly provided screenshots from this run; never link stale disk PNGs if empty
        candidates = list(shot_paths)
    else:
        with _SHOTS_LOCK:
            candidates = list(_LAST_SAVED_SHOTS.get(tc_id, []))
    valid = [str(Path(p).resolve()) for p in candidates if p and Path(p).is_file()]

    if not valid and shot_paths is None:
        tc_folder = Path(SCREENSHOT_DIR).resolve() / tc_id
        if tc_folder.is_dir():
            pngs = sorted(tc_folder.glob("*.png"), key=lambda item: item.stat().st_mtime)
            valid = [str(p.resolve()) for p in pngs]

    if not valid:
        return None
    fail_shots = [p for p in valid if "_FAIL.png" in p]
    return fail_shots[-1] if fail_shots else valid[-1]


def check_excel_ready(test_case_id: str) -> None:
    excel_path, sheet_name = _active_excel_and_sheet()
    print(f"Checking Excel: {excel_path} [Sheet: {sheet_name}] for {test_case_id}")
    wb = openpyxl.load_workbook(excel_path, read_only=True)
    try:
        ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
        row, columns = _find_row_and_columns(ws, test_case_id)
        ws_title = ws.title
    finally:
        wb.close()

    if row is None:
        raise SystemExit(
            f"{test_case_id} not found in column A of sheet '{ws_title}' in {excel_path}"
        )
    missing = [k for k, v in columns.items() if v is None]
    print(f"Row {row} found in '{ws_title}'. Missing columns: {missing or 'none'}")
    try:
        with open(excel_path, "ab"):
            pass
    except PermissionError as exc:
        raise SystemExit("Close the Excel file first, then run again.") from exc


def validate_excel_test_ids(test_case_ids: Sequence[str]) -> None:
    """Validate all target Test Case IDs in a single read-only workbook pass before suite execution."""
    if not test_case_ids:
        return
    excel_path, sheet_name = _active_excel_and_sheet()
    try:
        with open(excel_path, "ab"):
            pass
    except PermissionError as exc:
        raise SystemExit(f"Close the Excel file first ({excel_path}), then run again.") from exc

    wb = openpyxl.load_workbook(excel_path, read_only=True)
    try:
        ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
        existing_ids = {
            str(ws.cell(r, 1).value or "").strip().lower()
            for r in range(1, ws.max_row + 1)
            if ws.cell(r, 1).value is not None
        }
        ws_title = ws.title
    finally:
        wb.close()

    missing = [tc for tc in test_case_ids if tc.strip().lower() not in existing_ids]
    if missing:
        print(f"[!] Warning: {len(missing)} Test Case ID(s) not found in '{ws_title}': {missing}")
    else:
        print(f"Verified {len(test_case_ids)} Test Case ID(s) in {excel_path} [Sheet: {ws_title}].")


def _apply_outcome_to_row(
    ws,
    row: int,
    columns: dict[str, int | None],
    test_case_id: str,
    actual: str,
    status: str,
    shot_paths: Sequence[str] | None,
) -> None:
    shot_file = _resolve_latest_screenshot(test_case_id, shot_paths)
    target_link = os.path.abspath(shot_file) if shot_file else EVIDENCE_LINK
    display_text = os.path.basename(shot_file) if shot_file else "Evidence Doc"

    values = {
        "actual": actual,
        "status": status,
        "evidence": display_text,
        "date": datetime.now().strftime("%d-%b-%Y"),
        "tester": os.getenv("TESTER_NAME") or TESTER_NAME,
    }
    for key, col in columns.items():
        if col:
            ws.cell(row, col).value = values[key]

    if columns["evidence"] and target_link:
        cell = ws.cell(row, columns["evidence"])
        cell.value = display_text
        cell.hyperlink = target_link
        cell.style = "Hyperlink"


def write_result(
    test_case_id: str,
    actual: str,
    status: str,
    shot_paths: Sequence[str] | None = None,
) -> None:
    excel_path, sheet_name = _active_excel_and_sheet()
    wb = openpyxl.load_workbook(excel_path)
    try:
        ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
        row, columns = _find_row_and_columns(ws, test_case_id)
        if row is None:
            print(f"[!] Warning: Row for {test_case_id} not found in sheet '{ws.title}'")
            return
        _apply_outcome_to_row(ws, row, columns, test_case_id, actual, status, shot_paths)
        wb.save(excel_path)
        print(f"Saved to: {os.path.abspath(excel_path)}  (sheet '{ws.title}', row {row})")
    finally:
        wb.close()


def write_results_batch(outcomes: Sequence[TestOutcome]) -> None:
    """Write all collected TestOutcomes into the Excel sheet in a single load + save pass."""
    if not outcomes:
        return
    excel_path, sheet_name = _active_excel_and_sheet()
    wb = openpyxl.load_workbook(excel_path)
    try:
        ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
        columns = _extract_columns(ws)
        row_index: dict[str, int] = {}
        for r in range(1, ws.max_row + 1):
            val = str(ws.cell(r, 1).value or "").strip().lower()
            if val and val not in row_index:
                row_index[val] = r

        updated = 0
        for item in outcomes:
            row = row_index.get(item.test_case_id.strip().lower())
            if row is None:
                print(f"[!] Warning: Row for {item.test_case_id} not found in sheet '{ws.title}'")
                continue
            _apply_outcome_to_row(
                ws,
                row,
                columns,
                item.test_case_id,
                item.actual,
                item.excel_status,
                item.shot_paths,
            )
            updated += 1

        wb.save(excel_path)
        print(f"Batch saved {updated} test result(s) to: {os.path.abspath(excel_path)} (sheet '{ws.title}')")
    finally:
        wb.close()


# =============================================================================
# 5. Unified Test Runner (called by every repXXX_*.py script)
# =============================================================================

def _parse_docstring(doc: str | None, fallback_title: str) -> tuple[str, str]:
    lines = [line.strip() for line in (doc or "").strip().splitlines() if line.strip()]
    if not lines:
        return fallback_title, fallback_title
    if lines[0].upper().startswith("REP-TC") and ":" in lines[0]:
        title = lines[0].split(":", 1)[1].strip()
    elif len(lines) > 1 and lines[0].upper().startswith("REP-TC"):
        title = lines[1]
    else:
        title = lines[0]
    return title, "\n".join(lines)


def run_report_test(
    test_case_id: str,
    route: str,
    test_fn: Callable[[ReportSession], str],
    doc: str | None = None,
    feature: str | None = None,
) -> TestOutcome:
    os.environ.setdefault("SHEET_NAME", SHEET_NAME)
    ctx = get_runner_context()
    reusing_session = bool(ctx and ctx.shared_session is not None)

    title, description = _parse_docstring(doc or test_fn.__doc__, test_case_id)
    reporter = create_allure_reporter()
    reporter.start_test(
        test_case_id, title, feature or title, description, f"{BASE_URL}{route}"
    )

    driver = None
    status = "failed"
    excel_status = "Fail"
    actual = ""
    shot_paths: list[str] = []
    error: BaseException | None = None

    try:
        if not (ctx and (ctx.skip_excel_check or ctx.defer_excel)):
            with reporter.step(f"Validate Excel worksheet row for {test_case_id}"):
                check_excel_ready(test_case_id)

        if reusing_session:
            session = ctx.shared_session  # type: ignore[assignment]
            session.bind_reporter(reporter)
            session.reset_for_next_test()
            driver = session.driver
        else:
            with reporter.step("Launch Chrome WebDriver"):
                driver, wait = start_browser()
            session = ReportSession(driver, wait, reporter)

        actual = test_fn(session)
        status = "passed"
        excel_status = "Pass"

        with reporter.step("Capture passing screenshot evidence"):
            shot_paths.append(save_shot(driver, test_case_id, "report", "PASS", reporter))

    except (ReportConfigError, BlockedTest) as exc:
        error = exc
        status = "skipped"
        excel_status = "Blocked"
        actual = f"Blocked - {exc}"
        if driver:
            try:
                shot_paths.append(save_shot(driver, test_case_id, "report", "BLOCKED", reporter))
            except Exception:
                pass
        reporter.attach_text(actual, "Execution prerequisite")

    except (SystemExit, SetupError, LoginError) as exc:
        error = exc
        actual = f"Setup failed - {short(exc)}"
        status = "broken"
        excel_status = "Fail"
        if driver:
            try:
                shot_paths.append(save_shot(driver, test_case_id, "setup", "FAIL", reporter))
            except Exception:
                pass
        attach_failure_diagnostics(driver, traceback.format_exc(), reporter)

    except Exception as exc:
        error = exc
        actual = short(exc)
        status = "failed" if isinstance(exc, AssertionError) else "broken"
        excel_status = "Fail"
        if driver:
            try:
                shot_paths.append(save_shot(driver, test_case_id, "report", "FAIL", reporter))
            except Exception:
                pass
        attach_failure_diagnostics(driver, traceback.format_exc(), reporter)

    finally:
        if driver and not reusing_session:
            try:
                driver.quit()
            except Exception:
                pass

        if not (ctx and ctx.defer_excel):
            try:
                with reporter.step(f"Write '{excel_status}' result to Excel"):
                    write_result(test_case_id, actual, excel_status, shot_paths=shot_paths)
            except Exception as excel_error:
                reporter.attach_text(
                    f"Excel update failed: {excel_error}\n{traceback.format_exc()}",
                    "Excel reporting error",
                )
                if status == "passed":
                    status = "broken"
                    actual += f" | Excel reporting failed: {excel_error}"

        reporter.finish(status, actual, error)

    outcome = TestOutcome(
        test_case_id=test_case_id,
        status=status,
        excel_status=excel_status,
        actual=actual,
        shot_paths=shot_paths,
    )
    if ctx is not None:
        ctx.last_outcome = outcome

    print(f"\n{test_case_id}: {excel_status} - {actual}")
    if ctx is None or ctx.raise_exit:
        if status in ("failed", "broken"):
            raise SystemExit(1)
        if status == "skipped":
            raise SystemExit(2)
    return outcome
