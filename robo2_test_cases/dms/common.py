"""
Clean POM + Allure + Excel test harness for the Robo2mation DMS test suite.

Architecture (pytest-free, compatible with standalone CLI, run_all.py persistent/parallel
workers, and app_gui.py --worker-test):
- dms_config.py      -> Loads dms/.env once, routes, directories & config validators
- allure_reporter.py -> Allure 2 lifecycle steps, screenshots & failure DOM/tracebacks
- pages/             -> Pure Selenium Page Object Model classes
- common.py          -> DmsSession facade, browser factory, Excel reporter & run_dms_test() runner
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import os
from pathlib import Path
import re
import sys
import time
import traceback
from typing import Callable, Sequence

# Ensure dms/ is importable regardless of working directory
DMS_DIR = Path(__file__).resolve().parent
if str(DMS_DIR) not in sys.path:
    sys.path.insert(0, str(DMS_DIR))

from allure_commons.types import AttachmentType  # noqa: E402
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

from allure_reporter import AllureReporter  # noqa: E402
import dms_config as cfg  # noqa: E402
from dms_config import DmsConfigError, require_env, require_other_user  # noqa: E402
from pages import (  # noqa: E402
    BulkUploadPage,
    CategorizationPage,
    DocumentViewPage,
    ExplorerPage,
    LoginError,
    LoginPage,
    MasterTablePage,
    ReviewPage,
    SetupError,
    UploadPage,
)

# Re-export convenient config constants
BASE_URL = cfg.BASE_URL
DOWNLOAD_DIR = str(cfg.DOWNLOAD_DIR)
SCREENSHOT_DIR = str(cfg.SCREENSHOT_DIR)
SAMPLE_DIR = str(cfg.SAMPLE_DIR)
EXTENSIONS = cfg.EXTENSIONS

_LAST_SAVED_SHOTS: dict[str, list[str]] = {}


class BlockedTest(RuntimeError):
    """Raised when required test configuration or accounts are missing."""


@dataclass
class TestOutcome:
    """Structured result returned by run_dms_test() for persistent/parallel orchestration."""

    test_case_id: str
    status: str  # passed | failed | broken | skipped
    excel_status: str  # Pass | Fail | Blocked
    actual: str
    shot_paths: list[str] = field(default_factory=list)
    row_entries: list[tuple[str, str, str | None]] = field(default_factory=list)
    multi_row: bool = False
    seconds: float = 0.0
    driver_broken: bool = False


@dataclass
class RunnerContext:
    """Active context injected by run_all.py when reusing browser sessions across tests."""

    shared_session: DmsSession | None = None
    defer_excel: bool = False
    raise_exit: bool = True
    last_outcome: TestOutcome | None = None


_ACTIVE_RUNNER_CONTEXT: RunnerContext | None = None


def set_runner_context(ctx: RunnerContext | None) -> None:
    """Bind or clear the active runner context used by run_dms_test()."""
    global _ACTIVE_RUNNER_CONTEXT
    _ACTIVE_RUNNER_CONTEXT = ctx


def get_runner_context() -> RunnerContext | None:
    return _ACTIVE_RUNNER_CONTEXT


# =============================================================================
# 1. POM + Allure Test Session Facade
# =============================================================================

class DmsSession:
    """High-level POM + Allure facade passed to every DMS test scenario."""

    def __init__(self, driver: WebDriver, wait: WebDriverWait, reporter: AllureReporter):
        self.driver = driver
        self.wait = wait
        self.reporter = reporter
        self.current_user_role: str | None = None
        self.main_tab: str | None = None
        self.login = LoginPage(driver, wait, cfg.BASE_URL, reporter)
        self.upload = UploadPage(driver, wait)
        self.document = DocumentViewPage(driver, wait)
        self.explorer = ExplorerPage(driver, wait)
        self.categorization = CategorizationPage(driver, wait)
        self.bulk_upload = BulkUploadPage(driver, wait)
        self.master_table = MasterTablePage(driver, wait)
        self.review = ReviewPage(driver, wait)

    def bind_reporter(self, reporter: AllureReporter) -> None:
        """Attach a fresh AllureReporter to a reused browser session."""
        self.reporter = reporter
        self.login.reporter = reporter

    def ensure_logged_in(self, role: str = "primary") -> None:
        """Log in only when the session is not already authenticated as `role`."""
        if role not in ("primary", "other"):
            raise ValueError(f"Unsupported user role: {role!r}")

        if self.current_user_role == role:
            # Verify browser didn't silently expire back to /login
            cur_url = (self.driver.current_url or "").lower()
            if cfg.same_base_url(cur_url, cfg.BASE_URL) and "/login" not in cur_url:
                return

        if role == "primary":
            if self.current_user_role is not None:
                self.login.logout()
            self.login.login()
            self.current_user_role = "primary"
        else:
            u2, p2 = require_other_user()
            if self.current_user_role is not None:
                self.login.logout()
            self.login.login_as(u2, p2)
            self.current_user_role = "other"

        if self.driver.window_handles:
            self.main_tab = self.driver.window_handles[0]

    def reset_for_next_test(self) -> None:
        """Close stray tabs and dismiss open alerts so a reused browser starts clean."""
        try:
            self.driver.switch_to.alert.dismiss()
        except (NoAlertPresentException, WebDriverException):
            pass

        handles = list(self.driver.window_handles)
        if handles:
            keep = self.main_tab if self.main_tab in handles else handles[0]
            self.main_tab = keep
            self.document.close_extra_tabs(keep)

    def is_driver_alive(self) -> bool:
        try:
            _ = self.driver.window_handles
            return True
        except Exception:
            return False

    def step(self, title: str):
        return self.reporter.step(title)

    def upload_document(
        self,
        ext: str = "pdf",
        doc_type: str | None = None,
        share: str | None = None,
        require_checker: bool = False,
        checker_name: str | None = None,
    ) -> dict:
        with self.step(f"Upload test .{ext} document"):
            return self.upload.upload_document(
                ext=ext,
                doc_type=doc_type,
                share=share,
                require_checker=require_checker,
                checker_name=checker_name,
            )

    def new_document(self, ext: str = "pdf", doc_type: str | None = None) -> dict:
        """Upload a fresh test document and open it in Document View."""
        info = self.upload_document(ext=ext, doc_type=doc_type)
        with self.step(f"Open document '{info['name']}' in Document View"):
            self.explorer.open_document(info["name"])
        return info

    def open_and_wait_for_ocr(self, name: str, timeout_seconds: int = 60) -> tuple[bool, str]:
        """Open `name`, wait for OCR status to become active, then return to main tab."""
        main_tab = self.driver.current_window_handle
        with self.step(f"Wait for OCR status on '{name}'"):
            self.explorer.open_document(name)
            ok, msg = self.document.wait_for_ocr_status(timeout_seconds=timeout_seconds)
            self.document.close_extra_tabs(main_tab)
        return ok, msg

    def as_other_user(self, fn: Callable):
        """Run `fn()` as OTHER_USERNAME/OTHER_PASSWORD and restore primary user."""
        prev_role = self.current_user_role or "primary"
        try:
            self.current_user_role = "other"
            return self.login.as_other_user(fn)
        finally:
            self.current_user_role = prev_role

    def review_as_checker(self, name: str, action: str) -> tuple[bool, str]:
        """Approve or reject `name` as the second user (checker)."""
        return self.as_other_user(lambda: self.review.review_document(name, action))

    def run_cleanup(self) -> None:
        """Best-effort teardown of test artifacts created during a test."""
        for cleanup_name, cleanup_fn in (
            ("categorization", self.categorization.cleanup_created_items),
            ("master_table", self.master_table.cleanup_created_methods),
            ("watermark", self.upload.cleanup_created_watermarks),
            ("saved_search", self.explorer.cleanup_created_saved_searches),
            ("bulk_templates", self.bulk_upload.cleanup_downloaded_templates),
            ("upload_temp_files", self.upload.cleanup_local_temp_files),
        ):
            try:
                cleanup_fn()
            except Exception as cleanup_exc:
                print(f"   [Warning] {cleanup_name} cleanup failed: {cleanup_exc}")


# =============================================================================
# 2. Browser, Screenshot & Allure Diagnostics
# =============================================================================

def create_allure_reporter() -> AllureReporter:
    return AllureReporter(cfg.ALLURE_RESULTS_DIR)


def start_browser(
    timeout: int = 15,
    download_dir: str | Path | None = None,
) -> tuple[WebDriver, WebDriverWait]:
    dl_dir = Path(download_dir).resolve() if download_dir else cfg.active_download_dir()
    dl_dir.mkdir(parents=True, exist_ok=True)

    options = Options()
    options.page_load_strategy = cfg.page_load_strategy()
    options.add_experimental_option(
        "prefs",
        {
            "download.default_directory": str(dl_dir),
            "download.prompt_for_download": False,
            "download.directory_upgrade": True,
            "plugins.always_open_pdf_externally": True,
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

    if cfg.is_headless():
        options.add_argument("--headless=new")
        options.add_argument("--window-size=1920,1080")
        options.add_argument("--disable-gpu")

    driver = webdriver.Chrome(options=options)
    try:
        driver.execute_cdp_cmd(
            "Browser.setDownloadBehavior",
            {"behavior": "allow", "downloadPath": str(dl_dir)},
        )
    except Exception:
        try:
            driver.execute_cdp_cmd(
                "Page.setDownloadBehavior",
                {"behavior": "allow", "downloadPath": str(dl_dir)},
            )
        except Exception:
            pass
    if not cfg.is_headless():
        driver.maximize_window()

    wait = WebDriverWait(
        driver,
        timeout,
        poll_frequency=0.2,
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
    tc_folder = Path(cfg.SCREENSHOT_DIR) / tc_id
    tc_folder.mkdir(parents=True, exist_ok=True)

    file_path = (tc_folder / f"{tc_id}_{slug}_{result}.png").resolve()
    driver.save_screenshot(str(file_path))
    _LAST_SAVED_SHOTS.setdefault(tc_id, []).append(str(file_path))
    print(f"   [Screenshot saved]: {file_path}")

    if reporter and reporter.test_uuid:
        reporter.attach_file(
            file_path,
            name=f"{tc_id} ({slug} - {result}) Screenshot",
            attachment_type=AttachmentType.PNG,
        )
    return str(file_path)


def attach_failure_diagnostics(
    driver: WebDriver | None,
    test_case_id: str,
    slug: str,
    tb_text: str = "",
    reporter: AllureReporter | None = None,
) -> None:
    if not (reporter and reporter.test_uuid):
        return
    if driver:
        try:
            reporter.attach_html(driver.page_source, f"Failure DOM ({slug})")
        except Exception:
            pass
    if tb_text:
        reporter.attach_text(tb_text, f"Python Traceback ({slug})")


def short(error: BaseException) -> str:
    lines = str(error).splitlines()
    first = lines[0].strip()[:140] if lines else ""
    if not first or first.lower() in ("message:", "message"):
        try:
            frames = [
                f for f in traceback.extract_tb(error.__traceback__)
                if "site-packages" not in f.filename
                and f.name not in ("run_dms_test", "<module>", "<lambda>")
            ]
            if frames:
                chain = " > ".join(f.name for f in frames)
                first = f"happened in {chain} (line {frames[-1].lineno})"
        except Exception:
            pass
    return f"{type(error).__name__}: {first}"


# =============================================================================
# 3. Excel Validation & Result Reporting (Single + Safe Batched)
# =============================================================================

def _find_row_and_columns(ws, test_case_id: str) -> tuple[int | None, dict[str, int | None]]:
    headers: dict[int, str] = {}
    for h_row in (cfg.HEADER_ROW, 1, 2, 3, 5):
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

    columns = {
        "actual": _col_of("actual"),
        "status": _col_of("status"),
        "evidence": _col_of(cfg.EVIDENCE_HEADER, "remark", "evidence", "screenshot", "screen shot"),
        "date": _col_of("date"),
        "tester": _col_of("tester"),
    }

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
    candidates = list(shot_paths or []) or list(_LAST_SAVED_SHOTS.get(tc_id, []))
    valid = [str(Path(p).resolve()) for p in candidates if p and Path(p).is_file()]

    if not valid:
        tc_folder = Path(cfg.SCREENSHOT_DIR) / tc_id
        if tc_folder.is_dir():
            pngs = sorted(tc_folder.glob("*.png"), key=lambda item: item.stat().st_mtime)
            valid = [str(p.resolve()) for p in pngs]

    if not valid:
        return None
    fail_shots = [p for p in valid if "_FAIL.png" in p]
    return fail_shots[-1] if fail_shots else valid[-1]


def check_excel_ready(test_case_id: str) -> None:
    excel_p, sheet_n = cfg.active_excel_and_sheet()
    print(f"Checking Excel: {excel_p} [Sheet: {sheet_n}] for {test_case_id}")
    wb = openpyxl.load_workbook(excel_p)
    try:
        ws = wb[sheet_n] if sheet_n in wb.sheetnames else wb.active
        row, columns = _find_row_and_columns(ws, test_case_id)
        if row is None:
            raise SetupError(f"{test_case_id} not found in column A of sheet '{ws.title}' in {excel_p}")
        missing = [k for k, v in columns.items() if v is None]
        print(f"Row {row} found in '{ws.title}'. Missing columns: {missing or 'none'}")
    finally:
        wb.close()
    try:
        with open(excel_p, "ab"):
            pass
    except PermissionError as exc:
        raise SetupError("Close the Excel file first, then run again.") from exc


def validate_excel_writable(test_case_ids: Sequence[str] = ()) -> tuple[str, str]:
    """Validate Excel workbook lock and (optionally) presence of all target IDs ONCE per run."""
    excel_p, sheet_n = cfg.active_excel_and_sheet()
    wb = openpyxl.load_workbook(excel_p)
    try:
        ws = wb[sheet_n] if sheet_n in wb.sheetnames else wb.active
        missing_ids = []
        for tc_id in test_case_ids:
            row, _ = _find_row_and_columns(ws, tc_id)
            if row is None:
                missing_ids.append(tc_id)
        if missing_ids:
            print(f"[!] Warning: TC IDs not found in '{ws.title}': {missing_ids[:10]}")
    finally:
        wb.close()
    try:
        with open(excel_p, "ab"):
            pass
    except PermissionError as exc:
        raise SetupError("Close the Excel file first, then run again.") from exc
    return excel_p, sheet_n


def _write_row_cells(ws, row: int, columns: dict[str, int | None], actual: str, status: str, shot_file: str | None) -> None:
    target_link = os.path.abspath(shot_file) if shot_file else cfg.EVIDENCE_LINK
    display_text = os.path.basename(shot_file) if shot_file else "Evidence Doc"
    values = {
        "actual": actual,
        "status": status,
        "evidence": display_text,
        "date": datetime.now().strftime("%d-%b-%Y"),
        "tester": os.getenv("TESTER_NAME") or cfg.TESTER_NAME,
    }
    for key, col in columns.items():
        if col:
            ws.cell(row, col).value = values[key]

    if columns["evidence"] and target_link:
        cell = ws.cell(row, columns["evidence"])
        cell.value = display_text
        cell.hyperlink = target_link
        cell.style = "Hyperlink"


def _write_multi_row_safe(ws, base_row: int, columns: dict[str, int | None], row_entries: Sequence[tuple[str, str, str | None]]) -> int:
    """Write consecutive Excel sub-rows starting at `base_row`, stopping if another TC ID starts."""
    written = 0
    for idx, (status, actual, shot_file) in enumerate(row_entries):
        target_row = base_row + idx
        if idx > 0:
            existing_id = str(ws.cell(target_row, 1).value or "").strip()
            if existing_id:
                print(
                    f"[!] Warning: Stopping multi-row write at row {target_row} "
                    f"(encountered next Test Case ID '{existing_id}')"
                )
                break
        _write_row_cells(ws, target_row, columns, actual, status, shot_file)
        written += 1
    return written


def write_result(
    test_case_id: str,
    actual: str,
    status: str,
    shot_paths: Sequence[str] | None = None,
) -> None:
    excel_p, sheet_n = cfg.active_excel_and_sheet()
    wb = openpyxl.load_workbook(excel_p)
    try:
        ws = wb[sheet_n] if sheet_n in wb.sheetnames else wb.active
        row, columns = _find_row_and_columns(ws, test_case_id)
        if row is None:
            print(f"[!] Warning: Row for {test_case_id} not found in sheet '{ws.title}'")
            return

        shot_file = _resolve_latest_screenshot(test_case_id, shot_paths)
        _write_row_cells(ws, row, columns, actual, status, shot_file)
        wb.save(excel_p)
        print(f"Saved to: {os.path.abspath(excel_p)}  (sheet '{ws.title}', row {row})")
    finally:
        wb.close()


def write_multi_row_results(
    test_case_id: str,
    row_entries: Sequence[tuple[str, str, str | None]],
) -> None:
    """Write consecutive Excel rows starting at `test_case_id` (used by DMS-TC032)."""
    excel_p, sheet_n = cfg.active_excel_and_sheet()
    wb = openpyxl.load_workbook(excel_p)
    try:
        ws = wb[sheet_n] if sheet_n in wb.sheetnames else wb.active
        base_row, columns = _find_row_and_columns(ws, test_case_id)
        if base_row is None:
            print(f"[!] Warning: Base row for {test_case_id} not found in sheet '{ws.title}'")
            return

        written = _write_multi_row_safe(ws, base_row, columns, row_entries)
        wb.save(excel_p)
        print(f"Saved {written} rows from row {base_row} to: {os.path.abspath(excel_p)}")
    finally:
        wb.close()


def write_results_batch(outcomes: Sequence[TestOutcome]) -> int:
    """Write multiple TestOutcome records in a single workbook open/save (zero lock clashes)."""
    if not outcomes:
        return 0
    excel_p, sheet_n = cfg.active_excel_and_sheet()
    wb = openpyxl.load_workbook(excel_p)
    updated = 0
    try:
        ws = wb[sheet_n] if sheet_n in wb.sheetnames else wb.active
        # Build row lookup map once (O(rows) instead of O(tests * rows))
        _, columns = _find_row_and_columns(ws, outcomes[0].test_case_id)
        row_map: dict[str, int] = {}
        for r in range(1, ws.max_row + 1):
            val = str(ws.cell(r, 1).value or "").strip().lower()
            if val and val not in row_map:
                row_map[val] = r

        for outcome in outcomes:
            row = row_map.get(outcome.test_case_id.strip().lower())
            if row is None:
                print(f"[!] Warning: Row for {outcome.test_case_id} not found in sheet '{ws.title}'")
                continue
            if outcome.multi_row and outcome.row_entries:
                _write_multi_row_safe(ws, row, columns, outcome.row_entries)
            else:
                shot_file = _resolve_latest_screenshot(outcome.test_case_id, outcome.shot_paths)
                _write_row_cells(ws, row, columns, outcome.actual, outcome.excel_status, shot_file)
            updated += 1

        wb.save(excel_p)
        print(f"Batch saved {updated} test result(s) to: {os.path.abspath(excel_p)} (sheet '{ws.title}')")
    finally:
        wb.close()
    return updated


# =============================================================================
# 4. Unified Test Runner (used by every tcXXX_*.py script)
# =============================================================================

def _parse_docstring(doc: str | None, fallback_title: str) -> tuple[str, str]:
    lines = [line.strip() for line in (doc or "").strip().splitlines() if line.strip()]
    if not lines:
        return fallback_title, fallback_title
    first = lines[0]
    if first.upper().startswith("DMS-TC") and len(lines) > 1:
        parts = first.split(None, 1)
        title = parts[1].strip() if len(parts) > 1 else lines[1]
    else:
        title = first
    return title, "\n".join(lines)


def run_dms_test(
    test_case_id: str,
    scenarios: Sequence[tuple[str, Callable[[DmsSession], tuple[bool, str]]]],
    doc: str | None = None,
    feature: str | None = None,
    required_env: Sequence[tuple[str, str]] = (),
    need_other_user: bool = False,
    multi_row: bool = False,
    summary_fn: Callable[[list[tuple[str, bool, str]]], str] | None = None,
    initial_user: str = "primary",
    shared_session: DmsSession | None = None,
    defer_excel: bool = False,
    raise_exit: bool = True,
) -> TestOutcome:
    """Execute one or more DMS scenarios with POM, Allure steps/evidence, and Excel reporting."""
    started_at = time.time()
    os.chdir(DMS_DIR)
    os.environ.setdefault("SHEET_NAME", cfg.SHEET_NAME)
    _LAST_SAVED_SHOTS.pop(str(test_case_id).strip(), None)

    # Honor active runner context injected by run_all.py (for session reuse / parallel workers)
    ctx = _ACTIVE_RUNNER_CONTEXT
    if ctx is not None:
        if shared_session is None and ctx.shared_session is not None:
            shared_session = ctx.shared_session
        defer_excel = defer_excel or ctx.defer_excel
        raise_exit = raise_exit and ctx.raise_exit

    owns_driver = shared_session is None
    title, description = _parse_docstring(doc, test_case_id)
    reporter = create_allure_reporter()
    reporter.start_test(test_case_id, title, feature or title, description, cfg.BASE_URL)

    driver = shared_session.driver if shared_session is not None else None
    session = shared_session
    status = "failed"
    excel_status = "Fail"
    actual = ""
    shot_paths: list[str] = []
    failed_shots: list[str] = []
    results: list[tuple[str, bool, str]] = []
    row_entries: list[tuple[str, str, str | None]] = []
    error: BaseException | None = None
    driver_broken = False

    try:
        # 1. Validate required environment variables BEFORE launching Chrome
        if need_other_user or initial_user == "other" or required_env:
            with reporter.step("Validate required test configuration"):
                if need_other_user or initial_user == "other":
                    require_other_user()
                for var_name, hint in required_env:
                    require_env(var_name, hint)

        # 2. Validate Excel row & file lock BEFORE launching Chrome (unless batched by runner)
        if not defer_excel:
            with reporter.step(f"Validate Excel worksheet row for {test_case_id}"):
                check_excel_ready(test_case_id)

        # 3. Launch or reuse browser & ensure authenticated session
        if owns_driver:
            with reporter.step("Launch Chrome WebDriver"):
                driver, wait = start_browser()
            session = DmsSession(driver, wait, reporter)
        else:
            assert session is not None
            session.bind_reporter(reporter)
            session.reset_for_next_test()

        session.ensure_logged_in(initial_user)

        # 4. Run each scenario in its own Allure step
        for label, scenario_fn in scenarios:
            slug = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_") or "step"
            ok = False
            msg = ""
            shot_file = None
            try:
                with reporter.step(label):
                    ok, msg = scenario_fn(session)
                    if not ok:
                        raise AssertionError(msg)
                shot_file = save_shot(driver, test_case_id, slug, "PASS", reporter)
                shot_paths.append(shot_file)
            except (DmsConfigError, BlockedTest):
                raise
            except (SetupError, LoginError) as setup_exc:
                error = setup_exc
                msg = str(setup_exc)
                shown = session.document.popup_text()
                if shown and shown.lower() not in msg.lower():
                    msg += f" - page said: {shown}"
                shot_file = save_shot(driver, test_case_id, slug, "FAIL", reporter)
                shot_paths.append(shot_file)
                failed_shots.append(shot_file)
                attach_failure_diagnostics(driver, test_case_id, slug, traceback.format_exc(), reporter)
                row_entries.append(("Fail", msg, shot_file))
                raise SetupError(f"{label}: {msg}") from setup_exc
            except AssertionError as assert_exc:
                error = assert_exc
                ok, msg = False, str(assert_exc)
                shown = session.document.popup_text()
                if shown and shown.lower() not in msg.lower():
                    msg += f" - page said: {shown}"
                shot_file = save_shot(driver, test_case_id, slug, "FAIL", reporter)
                shot_paths.append(shot_file)
                failed_shots.append(shot_file)
                attach_failure_diagnostics(driver, test_case_id, slug, traceback.format_exc(), reporter)
            except Exception as exc:
                error = exc
                status = "broken"
                if isinstance(exc, WebDriverException) and not session.is_driver_alive():
                    driver_broken = True
                ok, msg = False, short(exc)
                try:
                    shown = session.document.popup_text()
                    if shown and shown.lower() not in msg.lower():
                        msg += f" - page said: {shown}"
                except Exception:
                    pass
                try:
                    shot_file = save_shot(driver, test_case_id, slug, "FAIL", reporter)
                    shot_paths.append(shot_file)
                    failed_shots.append(shot_file)
                    attach_failure_diagnostics(driver, test_case_id, slug, traceback.format_exc(), reporter)
                except Exception:
                    pass

            print(f"{label:28} -> {'PASS' if ok else 'FAIL'} ({msg})")
            results.append((label, ok, msg))
            row_entries.append(("Pass" if ok else "Fail", msg, shot_file))

        if results and all(ok for _, ok, _ in results):
            status = "passed"
            excel_status = "Pass"
        else:
            excel_status = "Fail"
            if status != "broken":
                status = "failed"

        if summary_fn is not None:
            actual = summary_fn(results)
        elif len(results) == 1:
            actual = results[0][2]
        else:
            actual = ". ".join(
                f"{lbl}: {'OK' if ok else 'FAILED'} - {msg}" for lbl, ok, msg in results
            )

    except (DmsConfigError, BlockedTest) as exc:
        error = exc
        status = "skipped"
        excel_status = "Blocked"
        actual = f"Blocked - {exc}"
        reporter.attach_text(actual, "Execution prerequisite")

    except (SetupError, LoginError, SystemExit) as exc:
        error = exc
        status = "broken"
        excel_status = "Fail"
        actual = f"Setup Error - {exc}"
        if driver and not failed_shots:
            try:
                shot_file = save_shot(driver, test_case_id, "setup", "FAIL", reporter)
                failed_shots.append(shot_file)
                attach_failure_diagnostics(driver, test_case_id, "setup", traceback.format_exc(), reporter)
            except Exception:
                pass
        if multi_row:
            fallback_shot = failed_shots[-1] if failed_shots else None
            while len(row_entries) < len(scenarios):
                row_entries.append(("Fail", actual, fallback_shot))

    except Exception as exc:
        error = exc
        status = "broken"
        if isinstance(exc, WebDriverException) and session and not session.is_driver_alive():
            driver_broken = True
        excel_status = "Fail"
        actual = short(exc)
        if driver:
            try:
                shot_file = save_shot(driver, test_case_id, "error", "FAIL", reporter)
                failed_shots.append(shot_file)
                attach_failure_diagnostics(driver, test_case_id, "error", traceback.format_exc(), reporter)
            except Exception:
                pass
        if multi_row:
            fallback_shot = failed_shots[-1] if failed_shots else None
            while len(row_entries) < len(scenarios):
                row_entries.append(("Fail", actual, fallback_shot))

    finally:
        if session is not None and not driver_broken:
            session.run_cleanup()
            if not owns_driver:
                try:
                    session.reset_for_next_test()
                except Exception:
                    driver_broken = True
        if owns_driver and driver:
            try:
                driver.quit()
            except Exception:
                pass
        if not defer_excel:
            try:
                with reporter.step(f"Write '{excel_status}' result to Excel"):
                    if multi_row and row_entries:
                        write_multi_row_results(test_case_id, row_entries)
                    else:
                        chosen_shots = failed_shots if failed_shots else shot_paths
                        write_result(test_case_id, actual, excel_status, shot_paths=chosen_shots)
            except Exception as excel_error:
                print(f"[!] Excel update failed: {excel_error}", flush=True)
                reporter.attach_text(
                    f"Excel update failed: {excel_error}\n{traceback.format_exc()}",
                    "Excel reporting error",
                )
                if status == "passed":
                    status = "broken"
                    actual += f" | Excel reporting failed: {excel_error}"

        reporter.finish(status, actual, error)

    chosen_shots = failed_shots if failed_shots else shot_paths
    outcome = TestOutcome(
        test_case_id=test_case_id,
        status=status,
        excel_status=excel_status,
        actual=actual,
        shot_paths=chosen_shots,
        row_entries=row_entries,
        multi_row=multi_row,
        seconds=time.time() - started_at,
        driver_broken=driver_broken,
    )
    if ctx is not None:
        ctx.last_outcome = outcome

    print(f"\n{test_case_id}: {excel_status} - {actual}")
    if raise_exit:
        if status in ("failed", "broken"):
            raise SystemExit(1)
        if status == "skipped":
            raise SystemExit(2)
    return outcome
