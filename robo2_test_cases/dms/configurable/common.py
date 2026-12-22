"""Shared runner, persistent POM session, Allure writer (no pytest), and batched Excel updater for Configurable tests."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import threading
import time
import traceback
from typing import Callable, Sequence
import uuid

# Ensure configurable/ precedes PROJECT_ROOT on sys.path so `import common` resolves here
CONFIGURABLE_DIR = Path(__file__).resolve().parent
DMS_DIR = CONFIGURABLE_DIR.parent
for _path in (str(DMS_DIR), str(CONFIGURABLE_DIR)):
    while _path in sys.path:
        sys.path.remove(_path)
    sys.path.insert(0, _path)

import openpyxl  # noqa: E402
from selenium import webdriver  # noqa: E402
from selenium.common.exceptions import (  # noqa: E402
    NoAlertPresentException,
    NoSuchElementException,
    StaleElementReferenceException,
    WebDriverException,
)
from selenium.webdriver.chrome.options import Options  # noqa: E402
from selenium.webdriver.support.ui import WebDriverWait  # noqa: E402

from configurable import configurable_config as cfg  # noqa: E402
from configurable.pages.login_page import LoginPage  # noqa: E402
from configurable.pages.user_management_page import FeatureDisabledError, UserManagementPage  # noqa: E402
from report.pages.base_page import POLL_INTERVAL  # noqa: E402

ALLURE_DIR = cfg.ALLURE_RESULTS_DIR
SHEET_NAME = cfg.SHEET_NAME
_THREAD_LOCAL = threading.local()


class BlockedTest(RuntimeError):
    """Raised when a required test prerequisite or .env credential is missing."""


@dataclass
class TestOutcome:
    """Structured outcome of a single Configurable test execution."""

    test_case_id: str
    status: str  # 'passed' | 'failed' | 'broken' | 'skipped'
    excel_status: str  # 'Pass' | 'Fail' | 'Blocked'
    actual: str
    shot_path: Path | None = None


@dataclass
class RunnerContext:
    """In-process execution context used by run_all.py for persistent Chrome & batched Excel I/O."""

    shared_session: ConfigurableSession | None = None
    defer_excel: bool = False
    raise_exit: bool = True
    last_outcome: TestOutcome | None = None
    created_pending_cleanup: list[str] = field(default_factory=list)


def get_runner_context() -> RunnerContext | None:
    return getattr(_THREAD_LOCAL, "ctx", None)


def set_runner_context(ctx: RunnerContext | None) -> None:
    _THREAD_LOCAL.ctx = ctx


class AllureStandaloneWriter:
    """Writes Allure 2 JSON result files without requiring pytest."""

    def __init__(self, test_id: str, name: str, description: str, url: str = "") -> None:
        ALLURE_DIR.mkdir(parents=True, exist_ok=True)
        self.uuid = str(uuid.uuid4())
        self.test_id = test_id
        self.name = name
        self.description = description
        self.url = url
        self.start_ms = int(time.time() * 1000)
        self.steps: list[dict] = []
        self.attachments: list[dict] = []

    @contextmanager
    def step(self, title: str):
        step_obj = {
            "name": title,
            "status": "passed",
            "start": int(time.time() * 1000),
            "stop": 0,
        }
        try:
            yield
        except Exception as exc:
            step_obj["status"] = "failed" if isinstance(exc, AssertionError) else "broken"
            step_obj["statusDetails"] = {"message": str(exc)}
            raise
        finally:
            step_obj["stop"] = int(time.time() * 1000)
            self.steps.append(step_obj)

    def attach_png(self, png_path: Path, label: str = "Screenshot") -> None:
        if not png_path.is_file():
            return
        target_name = f"{uuid.uuid4()}-attachment.png"
        (ALLURE_DIR / target_name).write_bytes(png_path.read_bytes())
        self.attachments.append({"name": label, "source": target_name, "type": "image/png"})

    def attach_html(self, html: str, label: str = "Failure Page DOM (HTML)") -> None:
        if not html:
            return
        target_name = f"{uuid.uuid4()}-attachment.html"
        (ALLURE_DIR / target_name).write_text(html, encoding="utf-8", errors="replace")
        self.attachments.append({"name": label, "source": target_name, "type": "text/html"})

    def attach_text(self, text: str, label: str = "Python Traceback") -> None:
        if not text:
            return
        target_name = f"{uuid.uuid4()}-attachment.txt"
        (ALLURE_DIR / target_name).write_text(text, encoding="utf-8", errors="replace")
        self.attachments.append({"name": label, "source": target_name, "type": "text/plain"})

    def finalize(self, status: str, message: str = "", trace: str = "") -> None:
        payload = {
            "uuid": self.uuid,
            "name": f"{self.test_id}: {self.name}",
            "fullName": f"Configurable.{self.test_id}",
            "testCaseId": self.test_id,
            "description": self.description,
            "status": status.lower(),
            "statusDetails": {"message": message, "trace": trace} if (message or trace) else {},
            "steps": self.steps,
            "attachments": self.attachments,
            "start": self.start_ms,
            "stop": int(time.time() * 1000),
            "labels": [
                {"name": "parentSuite", "value": "Robo2mation"},
                {"name": "suite", "value": "Configurable"},
                {"name": "feature", "value": "User Management & Access Controls"},
                {"name": "framework", "value": "custom-selenium"},
            ],
            "links": [{"name": "Target route", "url": self.url, "type": "link"}] if self.url else [],
        }
        out = ALLURE_DIR / f"{self.uuid}-result.json"
        out.write_text(json.dumps(payload, indent=2), encoding="utf-8")


class ConfigurableSession:
    """High-level POM facade with username-aware persistent session reuse."""

    def __init__(
        self,
        driver: webdriver.Chrome,
        wait: WebDriverWait,
        allure_writer: AllureStandaloneWriter,
        download_dir: Path | None = None,
    ):
        self.driver = driver
        self.wait = wait
        self.allure = allure_writer
        self.base_url = cfg.base_url()
        self.download_dir = Path(download_dir).resolve() if download_dir else cfg.active_download_dir()
        self.login_page = LoginPage(driver, wait)
        self.user_page = UserManagementPage(driver, wait)
        self.current_role: str | None = None
        self.main_tab = driver.window_handles[0] if driver.window_handles else ""

    def bind_allure(self, allure_writer: AllureStandaloneWriter) -> None:
        self.allure = allure_writer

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

    def step(self, title: str):
        return self.allure.step(title)

    def login_as_role(self, role: str) -> str:
        profile = cfg.get_profile(role)
        # Reuse existing browser session whenever already authenticated as the exact same username
        if self.login_page.active_username.casefold() == profile.username.casefold():
            cur_url = ""
            try:
                cur_url = (self.driver.current_url or "").casefold()
            except WebDriverException:
                cur_url = ""
            on_login_screen = "/login" in cur_url and "report" not in cur_url
            if not on_login_screen:
                self.current_role = role
                return profile.username
            self.login_page.active_username = ""

        with self.step(f"Login as role '{role}' ({profile.username})"):
            if self.login_page.active_username:
                self.login_page.logout_if_needed(self.base_url)
            self.login_page.login_expect_success(self.base_url, profile.username, profile.password)
            self.current_role = role
            if self.driver.window_handles:
                self.main_tab = self.driver.window_handles[0]
        return profile.username

    def logout(self) -> None:
        self.login_page.logout_if_needed(self.base_url)
        self.current_role = None

    def open_route(self, route: str) -> None:
        with self.step(f"Open route: {route}"):
            self.user_page.open(self.base_url, route)

    def ensure_maker_checker_enabled(self) -> None:
        """Verify User Approval Requests is enabled on the server (raises FeatureDisabledError/Blocked if off)."""
        with self.step("Verify User Approval Requests feature is enabled on server"):
            self.user_page.open(self.base_url, cfg.APPROVAL_ROUTE)

    def cleanup_pending_request(self, username: str, *, require_update: bool = False, reason: str = "Automated QA cleanup") -> None:
        """Best-effort cleanup rejecting a temporary pending request so tests remain idempotent."""
        if not username:
            return
        for role in ("user_checker", "admin", "maker_checker"):
            try:
                self.login_as_role(role)
                self.user_page.open(self.base_url, cfg.APPROVAL_ROUTE)
                self.user_page.search_table(username)
                self.user_page.select_pending_row_for(username, require_update=require_update)
                self.user_page.reject_selected_request(reason)
                return
            except Exception:
                continue


def start_browser(
    use_sso_profile: bool = False,
    download_dir: Path | None = None,
    timeout: int = 15,
) -> tuple[webdriver.Chrome, WebDriverWait]:
    dl_dir = Path(download_dir).resolve() if download_dir else cfg.active_download_dir()
    dl_dir.mkdir(parents=True, exist_ok=True)

    opts = Options()
    opts.page_load_strategy = cfg.page_load_strategy()
    opts.add_argument("--disable-notifications")
    opts.add_argument("--disable-extensions")
    opts.add_argument("--disable-background-networking")
    opts.add_argument("--disable-sync")
    opts.add_argument("--disable-default-apps")
    opts.add_argument("--no-first-run")
    opts.add_argument("--disable-popup-blocking")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--disable-renderer-backgrounding")
    opts.add_argument("--disable-background-timer-throttling")

    if use_sso_profile:
        user_data_dir = cfg.env_value("CHROME_USER_DATA_DIR")
        profile_path = Path(user_data_dir) if user_data_dir else (CONFIGURABLE_DIR / ".chrome_ms_sso_profile")
        profile_path.mkdir(parents=True, exist_ok=True)
        opts.add_argument(f"--user-data-dir={profile_path}")
        profile_dir = cfg.env_value("CHROME_PROFILE_DIR")
        if profile_dir:
            opts.add_argument(f"--profile-directory={profile_dir}")

    sso_headless = cfg.env_bool("CONFIGURABLE_SSO_HEADLESS", default=False)
    if (cfg.is_headless() and not use_sso_profile) or (use_sso_profile and sso_headless):
        opts.add_argument("--headless=new")
        opts.add_argument("--window-size=1920,1080")
        opts.add_argument("--disable-gpu")
    else:
        opts.add_argument("--start-maximized")

    prefs = {
        "download.default_directory": str(dl_dir),
        "download.prompt_for_download": False,
        "download.directory_upgrade": True,
        "profile.default_content_setting_values.automatic_downloads": 1,
        "safebrowsing.enabled": False,
        "credentials_enable_service": False,
        "profile.password_manager_enabled": False,
        "profile.password_manager_leak_detection": False,
    }
    opts.add_experimental_option("prefs", prefs)
    driver = webdriver.Chrome(options=opts)
    wait = WebDriverWait(
        driver,
        timeout,
        poll_frequency=POLL_INTERVAL,
        ignored_exceptions=(NoSuchElementException, StaleElementReferenceException),
    )
    return driver, wait


def _save_evidence(driver: webdriver.Chrome, test_case_id: str, suffix: str) -> Path:
    folder = cfg.evidence_dir() / test_case_id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{test_case_id}_configurable_{suffix}.png"
    driver.save_screenshot(str(path))
    print(f"   [Screenshot saved]: {path}")
    return path


def _extract_columns(ws) -> dict[str, int | None]:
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
            if not kw:
                continue
            for col, text in headers.items():
                if kw in text:
                    return col
        return None

    return {
        "actual": _col_of("actual"),
        "status": _col_of("status"),
        "evidence": _col_of(cfg.EVIDENCE_HEADER, "remark", "evidence", "screenshot", "screen shot"),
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


def validate_excel_test_ids(test_case_ids: Sequence[str]) -> None:
    """Validate all target CON-TCxxx IDs in a single read-only pass before suite execution."""
    if not test_case_ids:
        return
    wb_path, sheet_name = cfg.active_excel_and_sheet()
    try:
        with open(wb_path, "ab"):
            pass
    except PermissionError as exc:
        raise SystemExit(f"Close the Excel file first ({wb_path}), then run again.") from exc

    wb = openpyxl.load_workbook(wb_path, read_only=True)
    try:
        ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
        existing = {
            str(ws.cell(r, 1).value or "").strip().casefold()
            for r in range(1, ws.max_row + 1)
            if ws.cell(r, 1).value is not None
        }
        ws_title = ws.title
    finally:
        wb.close()

    missing = [tc for tc in test_case_ids if tc.strip().casefold() not in existing]
    if missing:
        print(f"[!] Warning: {len(missing)} Test Case ID(s) not found in '{ws_title}': {missing}")
    else:
        print(f"Verified {len(test_case_ids)} Test Case ID(s) in {wb_path} [Sheet: {ws_title}].")


def _apply_row(
    ws,
    row_idx: int,
    columns: dict[str, int | None],
    status: str,
    actual_result: str,
    shot_path: Path | None,
) -> None:
    shot_file = str(shot_path.resolve()) if shot_path and shot_path.is_file() else ""
    target_link = shot_file or cfg.EVIDENCE_LINK
    display_text = shot_path.name if shot_file and shot_path else "Evidence Doc"

    values = {
        "actual": actual_result[:500],
        "status": status,
        "evidence": display_text,
        "date": datetime.now().strftime("%d-%b-%Y"),
        "tester": os.getenv("TESTER_NAME") or cfg.TESTER_NAME,
    }
    for key, col in columns.items():
        if col:
            ws.cell(row=row_idx, column=col, value=values[key])

    if columns["evidence"] and target_link:
        cell = ws.cell(row=row_idx, column=columns["evidence"])
        cell.value = display_text
        cell.hyperlink = target_link
        cell.style = "Hyperlink"


def _update_excel(
    test_case_id: str,
    status: str,
    actual_result: str,
    shot_path: Path | None = None,
) -> None:
    wb_path, sheet_name = cfg.active_excel_and_sheet()
    print(f"Checking Excel: {wb_path} [Sheet: {sheet_name}] for {test_case_id}")
    try:
        wb = openpyxl.load_workbook(wb_path)
    except PermissionError as exc:
        print(f"[!] Excel update skipped (close workbook to save): {exc}")
        return

    try:
        ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
        row_idx, columns = _find_row_and_columns(ws, test_case_id)
        if row_idx is None:
            print(f"Warning: {test_case_id} not found in sheet '{ws.title}'.")
            return
        _apply_row(ws, row_idx, columns, status, actual_result, shot_path)
        try:
            wb.save(wb_path)
            print(f"Saved to: {wb_path} (sheet '{ws.title}', row {row_idx})")
        except PermissionError as exc:
            print(f"[!] Excel save skipped (file is locked/open): {exc}")
    finally:
        wb.close()


def write_results_batch(outcomes: Sequence[TestOutcome]) -> None:
    """Write all collected Configurable TestOutcomes in one single load + save pass."""
    if not outcomes:
        return
    wb_path, sheet_name = cfg.active_excel_and_sheet()
    wb = openpyxl.load_workbook(wb_path)
    try:
        ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
        columns = _extract_columns(ws)
        row_index: dict[str, int] = {}
        for r in range(1, ws.max_row + 1):
            val = str(ws.cell(r, 1).value or "").strip().casefold()
            if val and val not in row_index:
                row_index[val] = r

        updated = 0
        for item in outcomes:
            row_idx = row_index.get(item.test_case_id.strip().casefold())
            if row_idx is None:
                print(f"[!] Warning: {item.test_case_id} not found in sheet '{ws.title}'.")
                continue
            _apply_row(ws, row_idx, columns, item.excel_status, item.actual, item.shot_path)
            updated += 1

        wb.save(wb_path)
        print(f"Batch saved {updated} test result(s) to: {os.path.abspath(wb_path)} (sheet '{ws.title}')")
    finally:
        wb.close()


def short_error(error: BaseException) -> str:
    lines = str(error).splitlines()
    first = lines[0].strip()[:220] if lines else ""
    if not first or first.lower() in ("message:", "message", "message: none"):
        try:
            frames = [
                f for f in traceback.extract_tb(error.__traceback__)
                if "site-packages" not in f.filename
                and f.name not in ("run_configurable_test", "<module>", "<lambda>")
            ]
            if frames:
                chain = " > ".join(f.name for f in frames)
                first = f"happened in {chain} (line {frames[-1].lineno})"
        except Exception:
            pass
    return f"{type(error).__name__}: {first}"


def run_configurable_test(
    test_case_id: str,
    route: str,
    test_fn: Callable[[ConfigurableSession], str],
    docstring: str | None = "",
    *,
    use_sso_profile: bool = False,
) -> TestOutcome:
    os.environ.setdefault("SHEET_NAME", cfg.SHEET_NAME)
    ctx = get_runner_context()
    reusing_session = bool(ctx and ctx.shared_session is not None and not use_sso_profile)

    title = (docstring or test_case_id).strip().splitlines()[0]
    full_url = f"{cfg.BASE_URL}/{route.lstrip('/')}" if cfg.BASE_URL else route
    allure_writer = AllureStandaloneWriter(test_case_id, title, docstring or "", url=full_url)

    driver = None
    status = "failed"
    excel_status = "Fail"
    actual = ""
    shot: Path | None = None
    tb_text = ""

    try:
        if reusing_session:
            session = ctx.shared_session  # type: ignore[assignment]
            session.bind_allure(allure_writer)
            session.reset_for_next_test()
            driver = session.driver
        else:
            driver, wait = start_browser(use_sso_profile=use_sso_profile)
            session = ConfigurableSession(driver, wait, allure_writer)

        actual = test_fn(session)
        shot = _save_evidence(driver, test_case_id, "PASS")
        allure_writer.attach_png(shot, "Pass Evidence")
        status = "passed"
        excel_status = "Pass"
    except (cfg.ConfigurableConfigError, BlockedTest, FeatureDisabledError) as exc:
        actual = f"Blocked - {exc}" if not str(exc).startswith("Blocked") else str(exc)
        status = "skipped"
        excel_status = "Blocked"
        if driver:
            try:
                shot = _save_evidence(driver, test_case_id, "BLOCKED")
                allure_writer.attach_png(shot, "Blocked Screenshot")
            except Exception:
                pass
        allure_writer.attach_text(actual, "Execution prerequisite")
    except Exception as exc:
        actual = short_error(exc)
        tb_text = traceback.format_exc()
        status = "failed" if isinstance(exc, AssertionError) else "broken"
        excel_status = "Fail"
        if driver:
            try:
                shot = _save_evidence(driver, test_case_id, "FAIL")
                allure_writer.attach_png(shot, "Failure Screenshot")
                allure_writer.attach_html(driver.page_source, "Failure Page DOM (HTML)")
            except Exception:
                pass
        allure_writer.attach_text(tb_text, "Python Traceback")
    finally:
        if driver and not reusing_session:
            try:
                driver.quit()
            except Exception:
                pass

        allure_writer.finalize(status, actual, tb_text)
        if not (ctx and ctx.defer_excel):
            _update_excel(test_case_id, excel_status, actual, shot_path=shot)

    outcome = TestOutcome(
        test_case_id=test_case_id,
        status=status,
        excel_status=excel_status,
        actual=actual,
        shot_path=shot,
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
