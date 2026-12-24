"""
Core POM + Data-Driven + Allure + Excel test harness for the Workflow test suite (WF-TC185 to WF-TC247).

Supports both:
- Standalone single-script runs (`python wf185_...py` / `app_gui.py`)
- High-speed in-process persistent browser worker pools (`run_all.py`) that preserve
  Chrome + `LoginPage._cookie_cache` across tests and batch Excel I/O into 1 read + 1 write.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import traceback
from typing import Callable, Iterator, Sequence

WORKFLOW_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = WORKFLOW_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(WORKFLOW_DIR) in sys.path:
    sys.path.remove(str(WORKFLOW_DIR))
sys.path.insert(0, str(WORKFLOW_DIR))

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
from selenium.webdriver.chrome.service import Service as ChromeService  # noqa: E402
from selenium.webdriver.remote.webdriver import WebDriver  # noqa: E402
from selenium.webdriver.support.ui import WebDriverWait  # noqa: E402

from workflow.allure_reporter import AllureReporter  # noqa: E402
from workflow.flows import BlockedTest, PendingEmailWatch, WorkflowFlowsMixin  # noqa: E402
from workflow.pages import (  # noqa: E402
    CaseFormPage,
    CaseListPage,
    CaseSummaryPage,
    DelegationPage,
    EmailNotificationChecker,
    GlobalSearchPage,
    LoginError,
    LoginPage,
    NotificationPage,
    ReassignPage,
    SetupError,
)
from workflow import workflow_config as cfg  # noqa: E402
from workflow import workflow_data as data  # noqa: E402
from workflow.workflow_config import (  # noqa: E402
    ALLURE_RESULTS_DIR,
    BASE_URL,
    DOWNLOAD_DIR as _DOWNLOAD_DIR_PATH,
    EVIDENCE_HEADER,
    EVIDENCE_LINK,
    HEADER_ROW,
    SAMPLE_DIR as _SAMPLE_DIR_PATH,
    SCREENSHOT_DIR as _SCREENSHOT_DIR_PATH,
    TESTER_NAME,
    WorkflowConfigError,
    active_excel_and_sheet as _config_active_excel_and_sheet,
    get_profile,
    is_headless,
    require_env,
    route_url,
)

# Re-export convenient path constants as strings (matching dms/common.py & report/common.py)
SCREENSHOT_DIR: str = str(_SCREENSHOT_DIR_PATH)
DOWNLOAD_DIR: str = str(_DOWNLOAD_DIR_PATH)
SAMPLE_DIR: str = str(_SAMPLE_DIR_PATH)

POLL_INTERVAL = 0.15

_LAST_SAVED_SHOTS: dict[str, list[str]] = {}
_SHOT_LOCK = threading.Lock()
_RUNNER_LOCAL = threading.local()


# =============================================================================
# 1. Runner Context & Outcome Models (In-Process Persistent Pool Support)
# =============================================================================

@dataclass
class TestOutcome:
    test_case_id: str
    status: str          # passed | failed | broken | skipped
    excel_status: str    # Pass | Fail | Blocked
    actual: str
    shot_paths: list[str] = field(default_factory=list)
    duration_s: float = 0.0


@dataclass
class RunnerContext:
    """Thread-local execution context bound by run_all.py for persistent browser & batched Excel."""

    session: WorkflowSession | None = None
    skip_excel_check: bool = False
    defer_excel_write: bool = False
    raise_on_exit: bool = False
    download_dir: Path | None = None
    last_outcome: TestOutcome | None = None


def set_runner_context(ctx: RunnerContext | None) -> None:
    _RUNNER_LOCAL.ctx = ctx


def get_runner_context() -> RunnerContext | None:
    return getattr(_RUNNER_LOCAL, "ctx", None)


# =============================================================================
# 2. High-Level POM + Allure Session Facade
# =============================================================================

class WorkflowSession(WorkflowFlowsMixin):
    """High-level facade combining Workflow Page Objects, multi-user switching, flows, and Allure steps."""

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
        self.download_dir: Path = Path(download_dir).resolve() if download_dir else cfg.active_download_dir()
        self.login = LoginPage(driver, wait, BASE_URL, reporter)
        self.cases = CaseListPage(driver, wait)
        self.form = CaseFormPage(driver, wait)
        self.summary = CaseSummaryPage(driver, wait)
        self.delegation = DelegationPage(driver, wait)
        self.reassign = ReassignPage(driver, wait)
        self.notifications = NotificationPage(driver, wait)
        self.email_checker = EmailNotificationChecker(cfg.email_settings())
        self.global_search = GlobalSearchPage(driver, wait)

        self._logged_in = False
        self.current_role = ""
        self.current_username = ""
        self._cleanups: list[tuple[str, Callable[[], None]]] = []
        self._active_email_watches: list[PendingEmailWatch] = []
        self.main_tab: str = driver.window_handles[0] if driver.window_handles else ""

    def bind_reporter(self, reporter: AllureReporter) -> None:
        """Attach a fresh AllureReporter for the next test executed on this persistent session."""
        self.reporter = reporter
        self.login.reporter = reporter

    def is_driver_alive(self) -> bool:
        try:
            _ = self.driver.window_handles
            return True
        except Exception:
            return False

    def reset_for_next_test(self) -> None:
        """Dismiss stray alerts, close open modals/extra tabs, and clear row selections before reusing Chrome."""
        self.close_email_watches()
        self._cleanups.clear()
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
        # Dismiss any lingering Bootstrap/SweetAlert modal or checked row selection left by the previous test
        try:
            self.driver.execute_script(
                """
                if (window.jQuery && window.jQuery.fn && window.jQuery.fn.modal) {
                    window.jQuery('.modal.in, .modal.show').modal('hide');
                }
                document.querySelectorAll('.modal.in button[data-dismiss="modal"], .modal.show button[data-dismiss="modal"], .modal.in .close, .modal.show .close, .swal2-confirm, .swal2-cancel').forEach(function(btn) {
                    if (btn.offsetParent !== null) { try { btn.click(); } catch (e) {} }
                });
                document.querySelectorAll('.modal-backdrop').forEach(function(el) { el.remove(); });
                if (document.body) document.body.classList.remove('modal-open');
                document.querySelectorAll('table tbody input[type="checkbox"]:checked, table thead input[type="checkbox"]:checked').forEach(function(cb) {
                    try { cb.click(); } catch (e) { cb.checked = false; }
                });
                """
            )
        except WebDriverException:
            pass

    def step(self, title: str):
        return self.reporter.step(title)

    def register_cleanup(self, name: str, fn: Callable[[], None]) -> None:
        """Register a LIFO cleanup callback executed in `finally` before test exit."""
        self._cleanups.append((name, fn))

    def close_email_watches(self) -> None:
        while self._active_email_watches:
            watch = self._active_email_watches.pop()
            try:
                watch.close()
            except Exception:
                pass

    def run_cleanups(self) -> None:
        self.close_email_watches()
        while self._cleanups:
            name, fn = self._cleanups.pop()
            try:
                fn()
            except Exception as exc:
                print(f"   [Warning] Cleanup '{name}' failed: {short(exc)}")

    def login_as_role(self, role_key: str) -> str:
        profile = get_profile(role_key)
        if self._logged_in:
            if (
                self.current_username.strip().casefold()
                == profile.username.strip().casefold()
            ):
                cur_url = ""
                try:
                    cur_url = (self.driver.current_url or "").casefold()
                except WebDriverException:
                    cur_url = ""
                on_login = "/login" in cur_url and "report" not in cur_url
                if not on_login:
                    self.current_role = role_key
                    return profile.username
                # Session expired back to /login — re-authenticate cleanly
                self._logged_in = False
                self.login.login_as(profile.username, profile.password)
                self._logged_in = True
                self.current_role = role_key
                self.current_username = profile.username
                return profile.username

            self.login.switch_user(
                profile.username,
                profile.password,
                previous_username=self.current_username,
            )
        else:
            self.login.login_as(profile.username, profile.password)
            self._logged_in = True
        self.current_role = role_key
        self.current_username = profile.username
        if self.driver.window_handles:
            self.main_tab = self.driver.window_handles[0]
        return profile.username

    def as_role(self, role_key: str, fn: Callable[[], object]):
        """Execute `fn()` as `role_key`, then restore the previous user session if one existed."""
        prev_role = self.current_role
        prev_user = self.current_username
        was_logged_in = self._logged_in

        self.login_as_role(role_key)
        try:
            return fn()
        finally:
            if was_logged_in and prev_role:
                if (
                    self.current_username.strip().casefold()
                    != prev_user.strip().casefold()
                ):
                    self.login_as_role(prev_role)


# =============================================================================
# 3. Browser, Screenshot & Allure Diagnostics
# =============================================================================

def create_allure_reporter() -> AllureReporter:
    return AllureReporter(ALLURE_RESULTS_DIR)


def start_browser(
    timeout: int = cfg.DEFAULT_TIMEOUT,
    download_dir: Path | None = None,
) -> tuple[WebDriver, WebDriverWait]:
    dl_dir = Path(download_dir).resolve() if download_dir else cfg.active_download_dir()
    dl_dir.mkdir(parents=True, exist_ok=True)

    options = Options()
    options.page_load_strategy = cfg.page_load_strategy()
    options.add_argument("--disable-notifications")
    options.add_argument("--disable-extensions")
    options.add_argument("--disable-background-networking")
    options.add_argument("--disable-sync")
    options.add_argument("--disable-default-apps")
    options.add_argument("--no-first-run")
    options.add_argument("--no-default-browser-check")
    options.add_argument("--disable-popup-blocking")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-renderer-backgrounding")
    options.add_argument("--disable-background-timer-throttling")
    options.add_experimental_option("excludeSwitches", ["enable-logging"])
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
    if is_headless():
        options.add_argument("--headless=new")
        options.add_argument("--window-size=1920,1080")
        options.add_argument("--disable-gpu")
    else:
        options.add_argument("--start-maximized")

    service = ChromeService()
    if os.name == "nt":
        service.creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    driver = webdriver.Chrome(service=service, options=options)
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
    with _SHOT_LOCK:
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
    slug: str = "error",
    tb_text: str = "",
    reporter: AllureReporter | None = None,
) -> None:
    if not (reporter and reporter.test_uuid):
        return
    if driver:
        try:
            reporter.attach_html(driver.page_source, f"Failure Page DOM ({slug})")
        except Exception:
            pass
    if tb_text:
        reporter.attach_text(tb_text, f"Python Traceback ({slug})")


def short(error: BaseException) -> str:
    lines = str(error).splitlines()
    first = lines[0].strip()[:160] if lines else ""
    if not first or first.rstrip(":").lower() == "message":
        try:
            frames = [
                f for f in traceback.extract_tb(error.__traceback__)
                if "site-packages" not in f.filename
                and f.name not in ("run_workflow_test", "<module>", "<lambda>")
            ]
            if frames:
                chain = " > ".join(f.name for f in frames)
                first = f"happened in {chain} (line {frames[-1].lineno})"
        except Exception:
            pass
    return f"{type(error).__name__}: {first}"


# =============================================================================
# 4. Excel Validation & Single-Pass Batched Result Reporting
# =============================================================================

@contextmanager
def _excel_file_lock(excel_path: str, timeout: float = 30.0) -> Iterator[None]:
    """Cross-process atomic lockfile so parallel runs never corrupt the Excel workbook."""
    lock_path = Path(f"{excel_path}.wf.lock")
    deadline = time.monotonic() + timeout
    fd: int | None = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()}".encode("ascii"))
            os.close(fd)
            fd = None
            break
        except FileExistsError:
            try:
                if lock_path.is_file() and (time.time() - lock_path.stat().st_mtime) > 120:
                    lock_path.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for Excel lock: {lock_path}")
            time.sleep(0.15)
    try:
        yield
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass


def _active_excel_and_sheet() -> tuple[str, str]:
    try:
        return _config_active_excel_and_sheet()
    except WorkflowConfigError as exc:
        raise SetupError(str(exc)) from exc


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
            if not kw:
                continue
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
    target_id = str(test_case_id).strip().casefold()
    target_row = next(
        (
            r for r in range(1, ws.max_row + 1)
            if str(ws.cell(r, 1).value or "").strip().casefold() == target_id
        ),
        None,
    )
    return target_row, columns


def _resolve_latest_screenshot(
    test_case_id: str,
    shot_paths: Sequence[str] | None = None,
) -> str | None:
    """Resolve screenshot for this run; never link stale screenshots when `shot_paths` is explicitly empty."""
    tc_id = str(test_case_id).strip()
    if shot_paths is not None:
        candidates = list(shot_paths)
    else:
        with _SHOT_LOCK:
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
    with _excel_file_lock(excel_path):
        wb = openpyxl.load_workbook(excel_path, read_only=True)
        try:
            ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
            row, columns = _find_row_and_columns(ws, test_case_id)
            title = ws.title
        finally:
            wb.close()
        if row is None:
            raise SetupError(
                f"{test_case_id} not found in column A of sheet '{title}' in {excel_path}"
            )
        missing = [k for k, v in columns.items() if v is None]
        print(f"Row {row} found in '{title}'. Missing columns: {missing or 'none'}")
        try:
            with open(excel_path, "ab"):
                pass
        except PermissionError as exc:
            raise SetupError("Close the Excel file first, then run again.") from exc


def validate_excel_test_ids(test_case_ids: Sequence[str]) -> list[str]:
    """Validate Excel writability and verify every requested Test Case ID exists in one read-only pass."""
    excel_path, sheet_name = _active_excel_and_sheet()
    wanted = {str(t).strip().casefold(): str(t).strip() for t in test_case_ids if t}
    with _excel_file_lock(excel_path):
        wb = openpyxl.load_workbook(excel_path, read_only=True)
        try:
            ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
            title = ws.title
            present = {
                str(row[0]).strip().casefold()
                for row in ws.iter_rows(min_col=1, max_col=1, values_only=True)
                if row and row[0] is not None
            }
        finally:
            wb.close()
        try:
            with open(excel_path, "ab"):
                pass
        except PermissionError as exc:
            raise SetupError("Close the Excel file first, then run again.") from exc

    missing = [orig for low, orig in wanted.items() if low not in present]
    print(
        f"Verified {len(wanted) - len(missing)}/{len(wanted)} Test Case ID(s) in "
        f"{excel_path} [Sheet: {title}]."
    )
    if missing:
        print(f"[!] Missing from sheet '{title}': {missing}")
    return missing


def _apply_row_update(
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

    if columns["evidence"]:
        cell = ws.cell(row, columns["evidence"])
        if target_link:
            cell.value = display_text
            cell.hyperlink = target_link
            cell.style = "Hyperlink"
        else:
            cell.value = display_text
            cell.hyperlink = None
            cell.style = "Normal"


def write_result(
    test_case_id: str,
    actual: str,
    status: str,
    shot_paths: Sequence[str] | None = None,
) -> None:
    excel_path, sheet_name = _active_excel_and_sheet()
    with _excel_file_lock(excel_path):
        wb = openpyxl.load_workbook(excel_path)
        try:
            ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
            row, columns = _find_row_and_columns(ws, test_case_id)
            if row is None:
                print(f"[!] Warning: Row for {test_case_id} not found in sheet '{ws.title}'")
                return
            _apply_row_update(ws, row, columns, test_case_id, actual, status, shot_paths)
            wb.save(excel_path)
            print(f"Saved to: {os.path.abspath(excel_path)}  (sheet '{ws.title}', row {row})")
        finally:
            wb.close()


def write_results_batch(outcomes: Sequence[TestOutcome]) -> int:
    """Write all collected TestOutcome objects to Excel in a single workbook load + save."""
    if not outcomes:
        return 0
    excel_path, sheet_name = _active_excel_and_sheet()
    saved = 0
    with _excel_file_lock(excel_path):
        wb = openpyxl.load_workbook(excel_path)
        try:
            ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
            columns = _extract_columns(ws)
            row_map = {
                str(ws.cell(r, 1).value or "").strip().casefold(): r
                for r in range(1, ws.max_row + 1)
                if ws.cell(r, 1).value is not None
            }
            for item in outcomes:
                row = row_map.get(item.test_case_id.strip().casefold())
                if row is None:
                    print(f"[!] Warning: Row for {item.test_case_id} not found in sheet '{ws.title}'")
                    continue
                _apply_row_update(
                    ws,
                    row,
                    columns,
                    item.test_case_id,
                    item.actual,
                    item.excel_status,
                    item.shot_paths,
                )
                saved += 1
            wb.save(excel_path)
            print(f"Batch saved {saved} test result(s) to: {os.path.abspath(excel_path)} (sheet '{ws.title}')")
        finally:
            wb.close()
    return saved


# =============================================================================
# 5. Unified Test Runner (called by every wfXXX_*.py script)
# =============================================================================

def _parse_docstring(doc: str | None, fallback_title: str) -> tuple[str, str]:
    lines = [line.strip() for line in (doc or "").strip().splitlines() if line.strip()]
    if not lines:
        return fallback_title, fallback_title
    first = lines[0]
    if first.upper().startswith("WF-TC") and ":" in first:
        title = first.split(":", 1)[1].strip()
    elif first.upper().startswith("WF-TC") and len(lines) > 1:
        parts = first.split(None, 1)
        title = parts[1].strip() if len(parts) > 1 else lines[1]
    else:
        title = first
    return title, "\n".join(lines)


def _run_scenarios(
    session: WorkflowSession,
    driver: WebDriver,
    reporter: AllureReporter,
    test_case_id: str,
    scenarios: Sequence[tuple[str, Callable[[WorkflowSession], tuple[bool, str]]]],
    shot_paths: list[str],
    failed_shots: list[str],
) -> tuple[str, str, str, BaseException | None]:
    results: list[tuple[str, bool, str]] = []
    status = "failed"
    last_error: BaseException | None = None

    for label, scenario_fn in scenarios:
        slug = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_") or "step"
        ok = False
        msg = ""
        try:
            with reporter.step(label):
                ok, msg = scenario_fn(session)
                if not ok:
                    raise AssertionError(msg)
            shot_file = save_shot(driver, test_case_id, slug, "PASS", reporter)
            shot_paths.append(shot_file)
        except (WorkflowConfigError, BlockedTest):
            raise
        except (SetupError, LoginError) as setup_exc:
            msg = str(setup_exc)
            shown = session.cases.popup_text()
            if shown and shown.lower() not in msg.lower():
                msg += f" - page said: {shown}"
            shot_file = save_shot(driver, test_case_id, slug, "FAIL", reporter)
            shot_paths.append(shot_file)
            failed_shots.append(shot_file)
            attach_failure_diagnostics(driver, slug, traceback.format_exc(), reporter)
            raise SetupError(f"{label}: {msg}") from setup_exc
        except AssertionError as assert_exc:
            last_error = assert_exc
            ok, msg = False, str(assert_exc)
            shown = session.cases.popup_text()
            if shown and shown.lower() not in msg.lower():
                msg += f" - page said: {shown}"
            shot_file = save_shot(driver, test_case_id, slug, "FAIL", reporter)
            shot_paths.append(shot_file)
            failed_shots.append(shot_file)
            attach_failure_diagnostics(driver, slug, traceback.format_exc(), reporter)
        except Exception as exc:
            last_error = exc
            status = "broken"
            ok, msg = False, short(exc)
            shown = session.cases.popup_text()
            if shown and shown.lower() not in msg.lower():
                msg += f" - page said: {shown}"
            shot_file = save_shot(driver, test_case_id, slug, "FAIL", reporter)
            shot_paths.append(shot_file)
            failed_shots.append(shot_file)
            attach_failure_diagnostics(driver, slug, traceback.format_exc(), reporter)

        print(f"{label:28} -> {'PASS' if ok else 'FAIL'} ({msg})")
        results.append((label, ok, msg))

    if results and all(ok for _, ok, _ in results):
        status = "passed"
        excel_status = "Pass"
    else:
        excel_status = "Fail"
        if status != "broken":
            status = "failed"

    if len(results) == 1:
        actual = results[0][2]
    else:
        actual = ". ".join(
            f"{lbl}: {'OK' if ok else 'FAILED'} - {msg}" for lbl, ok, msg in results
        )
    return status, excel_status, actual, last_error


def run_workflow_test(
    test_case_id: str,
    test_fn: Callable[[WorkflowSession], str] | Sequence[tuple[str, Callable[[WorkflowSession], tuple[bool, str]]]],
    route: str = cfg.ROUTE_INBOX,
    doc: str | None = None,
    feature: str | None = None,
    required_env: Sequence[tuple[str, str]] = (),
    required_roles: Sequence[str] = (),
    required_process_key: str | None = None,
    auto_login_role: str | None = None,
) -> TestOutcome:
    """Execute a Workflow test with POM, Allure, optional persistent session reuse, and Excel reporting."""
    started = time.monotonic()
    runner_ctx = get_runner_context()
    owns_browser = runner_ctx is None or runner_ctx.session is None
    with _SHOT_LOCK:
        _LAST_SAVED_SHOTS.pop(str(test_case_id).strip(), None)

    fallback_doc = test_fn.__doc__ if callable(test_fn) else None
    title, description = _parse_docstring(doc or fallback_doc, test_case_id)
    page_link = route_url(route) if BASE_URL else ""
    reporter = create_allure_reporter()
    reporter.start_test(test_case_id, title, feature or title, description, page_link)

    driver: WebDriver | None = None
    session: WorkflowSession | None = None
    status = "failed"
    excel_status = "Fail"
    actual = ""
    shot_paths: list[str] = []
    failed_shots: list[str] = []
    error: BaseException | None = None

    try:
        # 1. Pre-validate environment, role credentials, and Excel row BEFORE launching Chrome
        if required_env or required_roles or required_process_key:
            with reporter.step("Validate required Workflow configuration & accounts"):
                for role_key in required_roles:
                    get_profile(role_key)
                if required_process_key and not data.get_process_name(required_process_key):
                    require_env(
                        f"WORKFLOW_PROCESS_{required_process_key.upper()}",
                        "(name of an active workflow process)",
                    )
                for var_name, hint in required_env:
                    require_env(var_name, hint)

        if not (runner_ctx and runner_ctx.skip_excel_check):
            with reporter.step(f"Validate Excel worksheet row for {test_case_id}"):
                check_excel_ready(test_case_id)

        # 2. Reuse persistent worker session or launch fresh browser
        if runner_ctx and runner_ctx.session is not None:
            session = runner_ctx.session
            driver = session.driver
            session.bind_reporter(reporter)
            session.reset_for_next_test()
        else:
            dl_dir = runner_ctx.download_dir if runner_ctx else None
            with reporter.step("Launch Chrome WebDriver"):
                driver, wait = start_browser(download_dir=dl_dir)
            session = WorkflowSession(driver, wait, reporter, download_dir=dl_dir)

        if auto_login_role:
            session.login_as_role(auto_login_role)

        # 3. Execute single test function or multi-scenario sequence
        if callable(test_fn):
            actual = test_fn(session)
            status = "passed"
            excel_status = "Pass"
            with reporter.step("Capture passing screenshot evidence"):
                shot_paths.append(save_shot(driver, test_case_id, "workflow", "PASS", reporter))
        else:
            status, excel_status, actual, error = _run_scenarios(
                session, driver, reporter, test_case_id, test_fn, shot_paths, failed_shots
            )

    except (WorkflowConfigError, BlockedTest) as exc:
        error = exc
        status = "skipped"
        excel_status = "Blocked"
        actual = str(exc)
        if driver:
            try:
                shot_paths.append(save_shot(driver, test_case_id, "workflow", "BLOCKED", reporter))
            except Exception:
                pass
        reporter.attach_text(actual, "Execution prerequisite")

    except (SetupError, LoginError, SystemExit) as exc:
        error = exc
        status = "broken"
        excel_status = "Fail"
        actual = f"Setup failed - {short(exc)}"
        if driver and not failed_shots:
            try:
                shot_file = save_shot(driver, test_case_id, "setup", "FAIL", reporter)
                failed_shots.append(shot_file)
            except Exception:
                pass
        attach_failure_diagnostics(driver, "setup", traceback.format_exc(), reporter)

    except Exception as exc:
        error = exc
        actual = short(exc)
        status = "failed" if isinstance(exc, AssertionError) else "broken"
        excel_status = "Fail"
        if driver:
            try:
                shot_file = save_shot(driver, test_case_id, "workflow", "FAIL", reporter)
                failed_shots.append(shot_file)
            except Exception:
                pass
        attach_failure_diagnostics(driver, "workflow", traceback.format_exc(), reporter)

    finally:
        if session is not None:
            session.run_cleanups()
        if owns_browser and driver is not None:
            try:
                driver.quit()
            except Exception:
                pass

        chosen_shots = failed_shots if failed_shots else shot_paths
        if not (runner_ctx and runner_ctx.defer_excel_write):
            try:
                with reporter.step(f"Write '{excel_status}' result to Excel"):
                    write_result(test_case_id, actual, excel_status, shot_paths=chosen_shots)
            except Exception as excel_error:
                print(f"[!] Excel update failed: {excel_error}", flush=True)
                reporter.attach_text(
                    f"Excel update failed: {excel_error}\n{traceback.format_exc()}",
                    "Excel reporting error",
                )
                if status == "passed":
                    status = "broken"
                    excel_status = "Fail"
                    actual += f" | Excel reporting failed: {excel_error}"

        reporter.finish(status, actual, error)

    outcome = TestOutcome(
        test_case_id=test_case_id,
        status=status,
        excel_status=excel_status,
        actual=actual,
        shot_paths=list(failed_shots if failed_shots else shot_paths),
        duration_s=time.monotonic() - started,
    )
    if runner_ctx is not None:
        runner_ctx.last_outcome = outcome

    print(f"\n{test_case_id}: {excel_status} - {actual}")
    if runner_ctx is None or runner_ctx.raise_on_exit:
        if status in ("failed", "broken"):
            raise SystemExit(1)
        if status == "skipped":
            raise SystemExit(2)
    return outcome
