from collections import OrderedDict
import ctypes
import io
import json
import os
import queue
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

IS_WINDOWS = os.name == "nt"
USE_DOCKER_VNC = bool(os.environ.get("SELENIUM_REMOTE_URL", "").strip())

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
ASSETS_DIR = PROJECT_ROOT / "assets"
REPORTS_DIR = Path(os.environ.get("WEB_REPORTS_DIR", str(PROJECT_ROOT / "web_reports")))
REPORTS_DIR.mkdir(parents=True, exist_ok=True)

if USE_DOCKER_VNC:
    SHARED_DOWNLOADS = Path(os.environ.get("SELENIUM_SHARED_DOWNLOADS", "/shared/downloads"))
    SHARED_DOWNLOADS.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(SHARED_DOWNLOADS, 0o777)
    except OSError:
        pass

WEB_USERNAME = os.environ.get("WEB_USERNAME", "").strip()
WEB_PASSWORD = os.environ.get("WEB_PASSWORD", "").strip()

security = HTTPBasic(auto_error=False)


# ---------------------------------------------------------------------------
# Windows DPI-aware Test Browser Capture (prevents blur & dashboard mirroring)
# ---------------------------------------------------------------------------
if IS_WINDOWS:
    from ctypes import wintypes

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Per-monitor DPI aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    _user32 = ctypes.windll.user32
    _gdi32 = ctypes.windll.gdi32
    _kernel32 = ctypes.windll.kernel32

    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    _user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
    _user32.EnumWindows.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetClassNameW.restype = ctypes.c_int
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetWindowDC.argtypes = [wintypes.HWND]
    _user32.GetWindowDC.restype = wintypes.HDC
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _user32.ReleaseDC.restype = ctypes.c_int
    _user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    _user32.PrintWindow.restype = wintypes.BOOL

    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    _gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.UINT,
    ]
    _gdi32.GetDIBits.restype = ctypes.c_int
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteObject.restype = wintypes.BOOL
    _gdi32.DeleteDC.argtypes = [wintypes.HDC]
    _gdi32.DeleteDC.restype = wintypes.BOOL

    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    _kernel32.GetProcessTimes.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    def _get_process_start_ft(pid: int) -> int:
        handle = _kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return 0
        try:
            c_ft = wintypes.FILETIME()
            e_ft = wintypes.FILETIME()
            k_ft = wintypes.FILETIME()
            u_ft = wintypes.FILETIME()
            if _kernel32.GetProcessTimes(
                handle, ctypes.byref(c_ft), ctypes.byref(e_ft), ctypes.byref(k_ft), ctypes.byref(u_ft)
            ):
                return (c_ft.dwHighDateTime << 32) | c_ft.dwLowDateTime
        finally:
            _kernel32.CloseHandle(handle)
        return 0

    def _find_selenium_browser_hwnd() -> Optional[int]:
        """Find the newest visible Chrome/Edge window that is NOT this web dashboard."""
        candidates = []

        def _cb(hwnd, _lparam):
            if not _user32.IsWindowVisible(hwnd) or _user32.IsIconic(hwnd):
                return True
            cls_buf = ctypes.create_unicode_buffer(64)
            _user32.GetClassNameW(hwnd, cls_buf, 64)
            if cls_buf.value != "Chrome_WidgetWin_1":
                return True

            length = _user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            title_buf = ctypes.create_unicode_buffer(length + 1)
            _user32.GetWindowTextW(hwnd, title_buf, length + 1)
            title = title_buf.value.strip()
            if not title or "robo2mation live web runner" in title.lower():
                return True

            rect = wintypes.RECT()
            if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w < 300 or h < 200:
                return True

            pid = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            start_ft = _get_process_start_ft(pid.value)
            candidates.append((start_ft, hwnd))
            return True

        _user32.EnumWindows(_WNDENUMPROC(_cb), 0)
        if not candidates:
            return None
        # Prefer the most recently launched browser window (Selenium's Chrome instance)
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    def _capture_hwnd_image(hwnd: int):
        """Capture a specific Windows HWND directly (works even behind other windows)."""
        from PIL import Image

        rect = wintypes.RECT()
        if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if w < 300 or h < 200:
            return None

        hwnd_dc = _user32.GetWindowDC(hwnd)
        if not hwnd_dc:
            return None
        mem_dc = None
        bmp = None
        old_obj = None
        try:
            mem_dc = _gdi32.CreateCompatibleDC(hwnd_dc)
            bmp = _gdi32.CreateCompatibleBitmap(hwnd_dc, w, h)
            old_obj = _gdi32.SelectObject(mem_dc, bmp)

            # PW_RENDERFULLCONTENT (2) captures GPU-accelerated Chrome cleanly
            ok = _user32.PrintWindow(hwnd, mem_dc, 2)
            if not ok:
                ok = _user32.PrintWindow(hwnd, mem_dc, 0)
            if not ok:
                return None

            bmi = _BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmi.biWidth = w
            bmi.biHeight = -h  # Top-down DIB
            bmi.biPlanes = 1
            bmi.biBitCount = 32
            bmi.biCompression = 0  # BI_RGB

            buf = ctypes.create_string_buffer(w * h * 4)
            lines = _gdi32.GetDIBits(mem_dc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
            if lines == 0:
                return None

            img = Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1).copy()
            # Reject completely black frames and fall back to full monitor
            if all(hi == 0 for _, hi in img.getextrema()):
                return None
            return img
        finally:
            if old_obj and mem_dc:
                _gdi32.SelectObject(mem_dc, old_obj)
            if bmp:
                _gdi32.DeleteObject(bmp)
            if mem_dc:
                _gdi32.DeleteDC(mem_dc)
            _user32.ReleaseDC(hwnd, hwnd_dc)


def verify_auth(credentials: Optional[HTTPBasicCredentials] = Depends(security)) -> None:
    """Optional Basic Auth gate. Active only if WEB_USERNAME and WEB_PASSWORD are set."""
    if not WEB_USERNAME or not WEB_PASSWORD:
        return
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Basic"},
        )
    valid_user = secrets.compare_digest(credentials.username, WEB_USERNAME)
    valid_pass = secrets.compare_digest(credentials.password, WEB_PASSWORD)
    if not (valid_user and valid_pass):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Basic"},
        )


SUITE_ORDER = ["core", "dms", "configurable", "report", "workflow"]
GUI_WORKER_SCRIPT = PROJECT_ROOT / "gui_worker.py"

CORE_PREFERRED_ORDER = [
    "authentication.py",
    "user_management.py",
    "group_management.py",
    "role_management.py",
    "department_management.py",
    "branch_management.py",
    "announcement.py",
    "test_mail.py",
    "sign_up_request.py",
    "signature_management.py",
    "profile_update.py",
    "master_table_management.py",
    "master_table_element_management.py",
    "master_table_record_management.py",
]
CORE_EXCLUDED_FILES = {"config.py", "helpers.py", "main.py", "__init__.py"}

SUITE_CONFIG = {
    "core": {
        "label": "Core",
        "module": "Core",
        "sheet": "Core",
        "dir": PROJECT_ROOT / "core",
        "pattern": "*.py",
        "runner": PROJECT_ROOT / "core" / "main.py",
    },
    "dms": {
        "label": "DMS",
        "module": "DMS",
        "sheet": "DMS",
        "dir": PROJECT_ROOT,
        "pattern": "tc[0-9]*.py",
        "runner": PROJECT_ROOT / "run_all.py",
    },
    "configurable": {
        "label": "Configurable",
        "module": "Configurable",
        "sheet": "Configurable",
        "dir": PROJECT_ROOT / "configurable",
        "pattern": "con[0-9]*.py",
        "runner": PROJECT_ROOT / "configurable" / "run_all.py",
    },
    "report": {
        "label": "Report",
        "module": "Report",
        "sheet": "Report",
        "dir": PROJECT_ROOT / "report",
        "pattern": "rep[0-9]*.py",
        "runner": PROJECT_ROOT / "report" / "run_all.py",
    },
    "workflow": {
        "label": "Workflow",
        "module": "Workflow",
        "sheet": "Workflow",
        "dir": PROJECT_ROOT / "workflow",
        "pattern": "wf[0-9]*.py",
        "runner": PROJECT_ROOT / "workflow" / "run_all.py",
    },
}


def _find_existing_excel(env: Dict[str, str]) -> Optional[Path]:
    raw = (env.get("EXCEL_PATH") or "").strip()
    if raw:
        p = Path(raw)
        if p.is_absolute():
            if p.is_file():
                return p
        else:
            for base in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
                cand = (base / p).resolve()
                if cand.is_file():
                    return cand
    for fallback in (
        PROJECT_ROOT / "Robo2mation_26Q1_Sanity_Test_Case_Doc.xlsx",
        PROJECT_ROOT.parent / "Robo2mation_26Q1_Sanity_Test_Case_Doc.xlsx",
    ):
        if fallback.is_file():
            return fallback
    return None


def _resolve_default_base_url() -> str:
    from env_config import resolve_default_base_url

    return resolve_default_base_url(PROJECT_ROOT)


def _validate_base_url(raw: str) -> tuple[bool, str]:
    from env_config import validate_base_url

    return validate_base_url(raw)


def _discover_core_tests() -> List[str]:
    """Return ordered runnable test scripts from `core/` (only files exposing `def run_tests`)."""
    import ast

    core_dir: Path = SUITE_CONFIG["core"]["dir"]
    if not core_dir.is_dir():
        return []
    found: List[str] = []
    for p in sorted(core_dir.glob("*.py")):
        if not p.is_file() or p.name in CORE_EXCLUDED_FILES or "copy" in p.name.lower():
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
            has_run_tests = any(
                isinstance(node, ast.FunctionDef) and node.name == "run_tests"
                for node in tree.body
            )
            if has_run_tests:
                found.append(p.name)
        except Exception:
            continue

    order_map = {name: idx for idx, name in enumerate(CORE_PREFERRED_ORDER)}
    found.sort(key=lambda name: (order_map.get(name, 999), name))
    return found


def _workflow_sanity_map() -> Dict[str, object]:
    """Return `{web_display_name: SanityTestCase}` for workflow/SanityTestingWorkflow."""
    root_str = str(PROJECT_ROOT)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    try:
        from workflow import sanity_bridge

        return sanity_bridge.web_test_map(app_dir=PROJECT_ROOT)
    except Exception:
        return {}


def discover_suites() -> Dict[str, dict]:
    per_suite = {}
    all_tests: List[str] = []
    wf_sanity = _workflow_sanity_map()

    for key in SUITE_ORDER:
        cfg = SUITE_CONFIG[key]
        suite_dir: Path = cfg["dir"]
        tests: List[str] = []
        if key == "core":
            tests = _discover_core_tests()
        else:
            if key == "workflow" and wf_sanity:
                tests.extend(wf_sanity.keys())
            if suite_dir.exists():
                tests.extend(sorted(p.name for p in suite_dir.glob(cfg["pattern"]) if p.is_file()))
        runner_path: Optional[Path] = cfg["runner"]
        per_suite[key] = {
            "key": key,
            "label": cfg["label"],
            "has_runner": bool(runner_path and runner_path.exists()),
            "tests": tests,
        }
        all_tests.extend(f"{key}/{name}" for name in tests)

    result = {
        "all": {
            "key": "all",
            "label": "All",
            "has_runner": True,
            "tests": all_tests,
        }
    }
    result.update(per_suite)
    return result


@dataclass
class TestJob:
    job_id: str
    suite: str
    mode: str  # "tests" or "suite"
    tests: List[str]
    extra_args: List[str] = field(default_factory=list)
    workers: int = 1
    headless: bool = False
    base_url: str = ""
    status: str = "queued"  # queued | running | passed | failed | stopped
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).strftime("%H:%M:%S UTC"))
    started_ts: Optional[float] = None
    finished_ts: Optional[float] = None
    return_code: Optional[int] = None
    report_url: Optional[str] = None
    total_tests: int = 0
    completed_tests: int = 0
    passed_count: int = 0
    blocked_count: int = 0
    failed_count: int = 0
    logs: List[str] = field(default_factory=list)
    cancel_requested: bool = False
    process: Optional[subprocess.Popen] = None

    def append_log(self, line: str) -> None:
        self.logs.append(line.rstrip("\r\n"))

    def to_summary(self, queue_position: Optional[int] = None) -> dict:
        duration = None
        if self.started_ts is not None:
            end = self.finished_ts if self.finished_ts is not None else time.time()
            duration = round(end - self.started_ts, 1)
        return {
            "job_id": self.job_id,
            "suite": self.suite,
            "mode": self.mode,
            "tests": self.tests,
            "workers": self.workers,
            "headless": self.headless,
            "base_url": self.base_url,
            "status": self.status,
            "created_at": self.created_at,
            "duration_sec": duration,
            "return_code": self.return_code,
            "report_url": self.report_url,
            "queue_position": queue_position,
            "total_tests": self.total_tests,
            "completed_tests": self.completed_tests,
            "passed_count": self.passed_count,
            "blocked_count": self.blocked_count,
            "failed_count": self.failed_count,
            "log_count": len(self.logs),
        }


class JobManager:
    def __init__(self) -> None:
        self.jobs: Dict[str, TestJob] = {}
        self.job_order: List[str] = []
        self.pending_queue: "queue.Queue[str]" = queue.Queue()
        self.lock = threading.Lock()
        self.worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
        self.worker_thread.start()

    def enqueue(
        self,
        suite: str,
        mode: str,
        tests: List[str],
        extra_args: List[str],
        workers: int = 1,
        headless: bool = False,
        base_url: str = "",
    ) -> TestJob:
        job_id = uuid.uuid4().hex[:10]
        eff_workers = 1 if USE_DOCKER_VNC else max(1, min(4, int(workers or 1)))
        eff_headless = False if USE_DOCKER_VNC else bool(headless)
        job = TestJob(
            job_id=job_id,
            suite=suite,
            mode=mode,
            tests=tests,
            extra_args=extra_args,
            workers=eff_workers,
            headless=eff_headless,
            base_url=base_url,
        )
        with self.lock:
            self.jobs[job_id] = job
            self.job_order.insert(0, job_id)
            if len(self.job_order) > 50:
                old_id = self.job_order.pop()
                self.jobs.pop(old_id, None)
        self.pending_queue.put(job_id)
        return job

    def get_queue_positions(self) -> Dict[str, int]:
        pos = {}
        idx = 1
        with self.lock:
            for jid in reversed(self.job_order):
                job = self.jobs.get(jid)
                if job and job.status == "queued":
                    pos[jid] = idx
                    idx += 1
        return pos

    def stop_job(self, job_id: str) -> bool:
        with self.lock:
            job = self.jobs.get(job_id)
        if not job:
            return False
        job.cancel_requested = True
        if job.status == "queued":
            job.status = "stopped"
            job.append_log("[INFO] Job cancelled before execution.")
            return True
        if job.process and job.process.poll() is None:
            job.append_log("[WARN] Stop requested by user. Terminating process...")
            try:
                if IS_WINDOWS:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(job.process.pid)],
                        capture_output=True,
                        timeout=15,
                    )
                else:
                    os.killpg(os.getpgid(job.process.pid), signal.SIGTERM)
            except Exception:
                try:
                    job.process.terminate()
                except Exception:
                    pass
            return True
        return False

    def _rel_script_for(self, suite_key: str, file_name: str) -> str:
        return file_name if suite_key == "dms" else f"{suite_key}/{file_name}"

    def _build_commands(self, job: TestJob) -> List[tuple]:
        """Group tests by suite and spawn ONE persistent-browser batch worker per module."""
        if not GUI_WORKER_SCRIPT.is_file():
            raise FileNotFoundError(f"Persistent worker not found: {GUI_WORKER_SCRIPT}")

        grouped: "OrderedDict[str, List[str]]" = OrderedDict()
        wf_sanity = _workflow_sanity_map()

        if job.mode == "suite":
            target_suites = SUITE_ORDER if job.suite == "all" else [job.suite]
            for s_key in target_suites:
                cfg = SUITE_CONFIG[s_key]
                suite_dir: Path = cfg["dir"]
                rel_list: List[str] = []
                if s_key == "core":
                    rel_list.extend(self._rel_script_for(s_key, name) for name in _discover_core_tests())
                else:
                    if s_key == "workflow" and wf_sanity:
                        rel_list.extend(case.rel_id for case in wf_sanity.values())
                    if suite_dir.exists():
                        scripts = sorted(p.name for p in suite_dir.glob(cfg["pattern"]) if p.is_file())
                        rel_list.extend(self._rel_script_for(s_key, name) for name in scripts)
                if rel_list:
                    grouped[s_key] = rel_list
        elif job.suite == "all":
            for item in job.tests:
                if "/" not in item:
                    raise ValueError(f"Expected '<suite>/<test_file>', got: {item}")
                s_key, raw_name = item.split("/", 1)
                if s_key not in SUITE_CONFIG:
                    raise ValueError(f"Unknown suite prefix: {s_key}")
                if s_key == "workflow" and raw_name in wf_sanity:
                    grouped.setdefault(s_key, []).append(wf_sanity[raw_name].rel_id)
                    continue
                safe_name = Path(raw_name).name
                test_path = SUITE_CONFIG[s_key]["dir"] / safe_name
                if not test_path.exists():
                    raise FileNotFoundError(f"Test script not found: {item}")
                grouped.setdefault(s_key, []).append(self._rel_script_for(s_key, safe_name))
        else:
            suite_dir = SUITE_CONFIG[job.suite]["dir"]
            for test_name in job.tests:
                if job.suite == "workflow" and test_name in wf_sanity:
                    grouped.setdefault(job.suite, []).append(wf_sanity[test_name].rel_id)
                    continue
                safe_name = Path(test_name).name
                test_path = suite_dir / safe_name
                if not test_path.exists():
                    raise FileNotFoundError(f"Test script not found: {safe_name}")
                grouped.setdefault(job.suite, []).append(self._rel_script_for(job.suite, safe_name))

        job.total_tests = sum(len(v) for v in grouped.values())
        eff_workers = 1 if USE_DOCKER_VNC else max(1, min(4, int(job.workers or 1)))
        eff_headless = False if USE_DOCKER_VNC else bool(job.headless)

        cmds: List[tuple] = []
        for s_key, rel_scripts in grouped.items():
            cfg = SUITE_CONFIG[s_key]
            cmd = [
                sys.executable,
                "-u",
                str(GUI_WORKER_SCRIPT),
                "--worker-module",
                cfg["module"],
                cfg["sheet"],
                str(eff_workers),
                "1" if eff_headless else "0",
                *rel_scripts,
            ]
            cmds.append((cmd, PROJECT_ROOT, cfg["module"], len(rel_scripts)))
        return cmds

    def _generate_allure_report(self, job: TestJob, job_allure_dir: Path) -> Optional[str]:
        allure_bin = shutil.which("allure") or shutil.which("allure.bat") or shutil.which("allure.cmd")
        if not allure_bin:
            job.append_log("[INFO] Allure CLI not found on PATH; skipping HTML report generation.")
            return None

        if not job_allure_dir.is_dir():
            return None
        copied = sum(1 for item in job_allure_dir.iterdir() if item.is_file())
        if copied == 0:
            return None

        out_dir = REPORTS_DIR / job.job_id
        try:
            proc = subprocess.run(
                [allure_bin, "generate", str(job_allure_dir), "-o", str(out_dir), "--clean"],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if proc.returncode == 0 and (out_dir / "index.html").exists():
                job.append_log(f"[INFO] Allure report generated ({copied} result artifacts).")
                return f"/reports/{job.job_id}/index.html"
            job.append_log(f"[WARN] Allure generate returned {proc.returncode}: {proc.stderr.strip()}")
        except Exception as exc:
            job.append_log(f"[WARN] Allure report generation failed: {exc}")
        return None

    def _handle_worker_line(self, job: TestJob, raw_line: str) -> None:
        line = raw_line.rstrip("\r\n")
        if not line:
            return
        prefix = "__GUI_EVT__:"
        if not line.startswith(prefix):
            job.append_log(line)
            return
        try:
            evt = json.loads(line[len(prefix):])
        except json.JSONDecodeError:
            job.append_log(line)
            return

        etype = evt.get("type")
        if etype == "info":
            job.append_log(f"   {evt.get('message', '')}")
        elif etype == "start":
            sc = str(evt.get("script", ""))
            job.append_log(f"[RUN ] {sc}")
        elif etype == "done":
            sc = str(evt.get("script", ""))
            st = str(evt.get("status", "fail")).lower()
            dur = float(evt.get("duration") or 0.0)
            actual = str(evt.get("actual") or "").strip()
            log_tail = str(evt.get("log_tail") or "").strip()
            job.completed_tests += 1
            if st == "pass":
                job.passed_count += 1
                lbl = "PASS"
            elif st == "blocked":
                job.blocked_count += 1
                lbl = "BLOCKED"
            else:
                job.failed_count += 1
                lbl = "FAIL"
            detail = f" - {actual}" if actual else ""
            job.append_log(
                f"[{job.completed_tests}/{job.total_tests or '?'}] {sc} -> {lbl} ({dur:.1f}s){detail}"
            )
            if log_tail and st != "pass":
                for ln in log_tail.splitlines():
                    job.append_log(f"      {ln}")
        elif etype == "excel_saved":
            job.append_log(
                f"[EXCEL] {evt.get('module')}: {evt.get('count')} result(s) saved in 1 batched pass."
            )

    def _worker_loop(self) -> None:
        while True:
            job_id = self.pending_queue.get()
            with self.lock:
                job = self.jobs.get(job_id)
            if not job or job.cancel_requested:
                self.pending_queue.task_done()
                continue

            job.status = "running"
            job.started_ts = time.time()
            url_note = f" | Base URL: {job.base_url}" if job.base_url else ""
            job.append_log(
                f"=== Starting Job {job.job_id} | Suite: {job.suite} | Mode: {job.mode} "
                f"| Workers: {job.workers} | Headless: {job.headless}{url_note} ==="
            )

            job_allure_dir = Path(tempfile.gettempdir()) / f"allure_job_{job.job_id}"
            shutil.rmtree(job_allure_dir, ignore_errors=True)
            job_allure_dir.mkdir(parents=True, exist_ok=True)

            env = os.environ.copy()
            env["PYTHONUNBUFFERED"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"
            if job.base_url:
                env["BASE_URL"] = job.base_url
            existing_pp = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = (
                f"{PROJECT_ROOT}{os.pathsep}{existing_pp}" if existing_pp else str(PROJECT_ROOT)
            )
            allure_str = str(job_allure_dir)
            for key in (
                "ALLURE_RESULTS_DIR",
                "DMS_ALLURE_RESULTS_DIR",
                "REPORT_ALLURE_RESULTS_DIR",
                "CONFIGURABLE_ALLURE_RESULTS_DIR",
                "WORKFLOW_ALLURE_RESULTS_DIR",
            ):
                env[key] = allure_str

            if USE_DOCKER_VNC:
                env["DOWNLOAD_DIR"] = str(SHARED_DOWNLOADS)

            if "ROBO2_SKIP_EXCEL" not in env:
                excel_file = _find_existing_excel(env)
                if excel_file is None:
                    env["ROBO2_SKIP_EXCEL"] = "1"
                    job.append_log("[INFO] Excel workbook not found on disk; running with ROBO2_SKIP_EXCEL=1.")
                else:
                    env["EXCEL_PATH"] = str(excel_file)

            overall_rc = 0
            try:
                commands = self._build_commands(job)
                if not commands:
                    job.append_log("[ERROR] No matching test scripts found to execute.")
                    overall_rc = 1

                for idx, (cmd, cwd, mod_label, test_cnt) in enumerate(commands, start=1):
                    if job.cancel_requested:
                        break
                    job.append_log(
                        f"\n[{idx}/{len(commands)}] Persistent Worker Batch: {mod_label} "
                        f"({test_cnt} test(s), workers={job.workers}, headless={job.headless})"
                    )

                    popen_kwargs = dict(
                        cwd=str(cwd),
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        bufsize=1,
                    )
                    if IS_WINDOWS:
                        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
                    else:
                        popen_kwargs["start_new_session"] = True

                    proc = subprocess.Popen(cmd, **popen_kwargs)
                    job.process = proc

                    assert proc.stdout is not None
                    for line in proc.stdout:
                        self._handle_worker_line(job, line)

                    rc = proc.wait()
                    job.process = None
                    job.append_log(f"[{idx}/{len(commands)}] {mod_label} batch exit code: {rc}")
                    if rc != 0:
                        overall_rc = rc

            except Exception as exc:
                job.append_log(f"[ERROR] Execution error: {exc}")
                overall_rc = 1
            finally:
                job.process = None
                job.finished_ts = time.time()
                job.return_code = overall_rc

                if job.cancel_requested:
                    job.status = "stopped"
                elif overall_rc == 0:
                    job.status = "passed"
                else:
                    job.status = "failed"

                job.report_url = self._generate_allure_report(job, job_allure_dir)
                shutil.rmtree(job_allure_dir, ignore_errors=True)
                job.append_log(
                    f"=== Finished Job {job.job_id} | Status: {job.status.upper()} | "
                    f"Pass: {job.passed_count} | Blocked: {job.blocked_count} | Fail: {job.failed_count} ==="
                )
                self.pending_queue.task_done()


manager = JobManager()
app = FastAPI(title="Robo2mation Web Runner")
app.mount("/reports", StaticFiles(directory=str(REPORTS_DIR), html=True), name="reports")
if ASSETS_DIR.exists():
    app.mount("/assets", StaticFiles(directory=str(ASSETS_DIR)), name="assets")


class RunJobRequest(BaseModel):
    suite: str
    mode: str = "tests"  # "tests" or "suite"
    tests: List[str] = []
    extra_args: List[str] = []
    workers: int = 1
    headless: bool = False
    base_url: Optional[str] = None


@app.get("/api/suites", dependencies=[Depends(verify_auth)])
def api_suites():
    return {"suites": discover_suites(), "default_base_url": _resolve_default_base_url()}


@app.post("/api/jobs", dependencies=[Depends(verify_auth)])
def api_create_job(payload: RunJobRequest):
    if payload.suite != "all" and payload.suite not in SUITE_CONFIG:
        raise HTTPException(status_code=400, detail="Unknown suite")
    if payload.mode not in ("tests", "suite"):
        raise HTTPException(status_code=400, detail="Invalid mode")
    if payload.mode == "tests" and not payload.tests:
        raise HTTPException(status_code=400, detail="Select at least one test case")
    raw_base_url = (payload.base_url or "").strip() or _resolve_default_base_url()
    ok_url, resolved_base_url = _validate_base_url(raw_base_url)
    if not ok_url:
        raise HTTPException(status_code=400, detail=resolved_base_url)
    job = manager.enqueue(
        payload.suite,
        payload.mode,
        payload.tests,
        payload.extra_args,
        workers=payload.workers,
        headless=payload.headless,
        base_url=resolved_base_url,
    )
    positions = manager.get_queue_positions()
    return job.to_summary(queue_position=positions.get(job.job_id))


@app.get("/api/jobs", dependencies=[Depends(verify_auth)])
def api_list_jobs():
    positions = manager.get_queue_positions()
    with manager.lock:
        items = [
            manager.jobs[jid].to_summary(queue_position=positions.get(jid))
            for jid in manager.job_order
            if jid in manager.jobs
        ]
    return {"jobs": items}


@app.get("/api/jobs/{job_id}", dependencies=[Depends(verify_auth)])
def api_get_job(job_id: str, offset: int = 0):
    with manager.lock:
        job = manager.jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    positions = manager.get_queue_positions()
    summary = job.to_summary(queue_position=positions.get(job_id))
    safe_offset = max(0, min(offset, len(job.logs)))
    summary["new_logs"] = job.logs[safe_offset:]
    summary["next_offset"] = len(job.logs)
    return summary


@app.post("/api/jobs/{job_id}/stop", dependencies=[Depends(verify_auth)])
def api_stop_job(job_id: str):
    ok = manager.stop_job(job_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Job not found or already finished")
    return {"stopped": True, "job_id": job_id}


@app.get("/health")
def health():
    return {"ok": True, "mode": "docker_novnc" if USE_DOCKER_VNC else "local_mjpeg"}


def _mjpeg_screen_generator(source: str = "auto", quality: str = "hd"):
    """Streams either the active Selenium browser window (sharp, no mirror) or full monitor."""
    import mss
    from PIL import Image

    # Quality profiles: (max_width, max_height, jpeg_quality, subsampling, interval_sec)
    profiles = {
        "ultra": (None, None, 94, 0, 0.25),   # Full native resolution, crisp 4:4:4 text
        "hd": (1920, 1080, 88, 0, 0.20),      # Sharp 1080p, crisp 4:4:4 text (default)
        "fast": (1280, 720, 74, 1, 0.20),     # Lower bandwidth
    }
    max_w, max_h, jpeg_q, subsampling, interval = profiles.get(quality, profiles["hd"])
    resample = getattr(Image, "Resampling", Image).LANCZOS

    with mss.mss() as sct:
        monitor = sct.monitors[1]
        while True:
            try:
                img = None
                if IS_WINDOWS and source == "auto":
                    hwnd = _find_selenium_browser_hwnd()
                    if hwnd:
                        img = _capture_hwnd_image(hwnd)

                if img is None:
                    shot = sct.grab(monitor)
                    img = Image.frombytes("RGB", shot.size, shot.rgb)

                if max_w and max_h and (img.width > max_w or img.height > max_h):
                    img.thumbnail((max_w, max_h), resample)

                buf = io.BytesIO()
                img.save(
                    buf,
                    format="JPEG",
                    quality=jpeg_q,
                    subsampling=subsampling,
                    optimize=False,
                )
                frame = buf.getvalue()
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
                )
            except Exception:
                time.sleep(0.75)
                continue
            time.sleep(interval)


@app.get("/live-screen", dependencies=[Depends(verify_auth)])
def live_screen(
    source: str = Query(default="auto", pattern="^(auto|monitor)$"),
    quality: str = Query(default="hd", pattern="^(ultra|hd|fast)$"),
):
    try:
        import mss  # noqa: F401
        from PIL import Image  # noqa: F401
    except ImportError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Missing screen-stream dependency: {exc}. Run: python -m pip install mss pillow",
        )
    return StreamingResponse(
        _mjpeg_screen_generator(source=source, quality=quality),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


DASHBOARD_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Robo2mation Live Web Runner</title>
  <link rel="icon" type="image/x-icon" href="/assets/app.ico" />
  <style>
    :root {
      --bg: #0f172a;
      --panel: #1e293b;
      --border: #334155;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --accent: #38bdf8;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      overflow-x: hidden;
    }
    header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
      padding: 10px 18px;
      background: var(--panel);
      border-bottom: 1px solid var(--border);
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
    }
    .brand-logo {
      height: 32px;
      width: auto;
      display: block;
      border-radius: 4px;
    }
    header h1 { margin: 0; font-size: 18px; letter-spacing: 0.3px; }
    header span { font-size: 12px; color: var(--muted); }
    .layout {
      display: grid;
      grid-template-columns: 390px 1fr;
      gap: 14px;
      padding: 14px;
      height: calc(100vh - 56px);
    }
    @media (max-width: 1024px) {
      .layout { grid-template-columns: 1fr; height: auto; }
    }
    .card {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 8px;
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }
    .card-header {
      padding: 9px 14px;
      border-bottom: 1px solid var(--border);
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
      font-weight: 600;
      font-size: 14px;
    }
    .tabs {
      display: grid;
      grid-template-columns: repeat(6, minmax(0, 1fr));
      border-bottom: 1px solid var(--border);
    }
    .tab {
      background: transparent;
      color: var(--muted);
      border: none;
      padding: 8px 3px;
      cursor: pointer;
      font-size: 11px;
      font-weight: 600;
      border-bottom: 2px solid transparent;
      text-align: center;
      line-height: 1.25;
    }
    .tab.active { color: var(--accent); border-bottom-color: var(--accent); }
    .controls {
      padding: 10px 12px;
      display: flex;
      flex-direction: column;
      gap: 8px;
      border-bottom: 1px solid var(--border);
    }
    input[type="text"], select {
      padding: 6px 9px;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: var(--bg);
      color: var(--text);
      font-size: 12px;
    }
    input[type="text"] { width: 100%; font-size: 13px; }
    .btn-row { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
    button {
      padding: 6px 10px;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: #0b1220;
      color: var(--text);
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }
    button:hover { border-color: var(--accent); }
    button.primary { background: #0284c7; border-color: #0284c7; }
    button.danger { background: #b91c1c; border-color: #b91c1c; }
    button.success { background: #15803d; border-color: #15803d; }
    .test-list {
      flex: 1;
      overflow-y: auto;
      padding: 8px 12px;
      min-height: 220px;
    }
    .test-item {
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 4px 0;
      font-size: 12.5px;
      cursor: pointer;
    }
    .suite-tag {
      font-size: 10px;
      font-weight: 700;
      text-transform: uppercase;
      padding: 1px 5px;
      border-radius: 4px;
      background: #0f172a;
      color: var(--accent);
      border: 1px solid var(--border);
      flex-shrink: 0;
    }
    .jobs-list {
      max-height: 185px;
      overflow-y: auto;
      border-top: 1px solid var(--border);
      padding: 8px 12px;
    }
    .job-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 6px 8px;
      margin-bottom: 6px;
      border-radius: 6px;
      background: var(--bg);
      border: 1px solid var(--border);
      font-size: 12px;
      cursor: pointer;
    }
    .job-row.selected { border-color: var(--accent); }
    .badge {
      padding: 2px 7px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 700;
      text-transform: uppercase;
    }
    .badge.queued { background: #334155; color: #e2e8f0; }
    .badge.running { background: #92400e; color: #fde68a; }
    .badge.passed { background: #14532d; color: #86efac; }
    .badge.failed { background: #7f1d1d; color: #fca5a5; }
    .badge.stopped { background: #3f3f46; color: #d4d4d8; }
    .right-col {
      display: grid;
      grid-template-rows: 1.35fr 1fr;
      gap: 14px;
      min-height: 0;
    }
    .live-stage {
      flex: 1;
      min-height: 360px;
      background: #000;
      display: flex;
      align-items: center;
      justify-content: center;
      overflow: hidden;
    }
    .live-stage:fullscreen {
      width: 100vw;
      height: 100vh;
      background: #000;
    }
    #vncFrame {
      width: 100%;
      height: 100%;
      border: none;
      object-fit: contain;
      background: #000;
      image-rendering: -webkit-optimize-contrast;
    }
    pre#logBox {
      margin: 0;
      padding: 12px;
      flex: 1;
      overflow: auto;
      background: #020617;
      color: #e2e8f0;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      line-height: 1.45;
      white-space: pre-wrap;
    }
    a.report-link {
      color: var(--accent);
      text-decoration: none;
      font-weight: 600;
      font-size: 12px;
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <img src="/assets/robo2_logo_40.png" alt="Robo2mation" class="brand-logo" onerror="this.style.display='none'" />
      <h1>Robo2mation Live Web Runner</h1>
    </div>
    <span>Cross-OS Browser Execution • No Local Install Required</span>
  </header>

  <div class="layout">
    <!-- Left Column: Suite & Test Selector + Job Queue -->
    <div class="card">
      <div class="tabs" id="suiteTabs"></div>
      <div class="controls">
        <div style="display:flex;flex-direction:column;gap:4px;">
          <label for="baseUrlInput" style="font-size:11px;font-weight:600;color:var(--muted);">Target Base URL</label>
          <div style="display:flex;gap:6px;align-items:center;">
            <input type="text" id="baseUrlInput" placeholder="https://customer.robo2mation.com" style="flex:1;" />
            <button type="button" onclick="resetBaseUrl()" title="Restore default Base URL from .env">Reset</button>
          </div>
        </div>
        <input type="text" id="searchBox" placeholder="Filter tests (e.g. auth, tc009, con001, rep017, wf002, wf185)..." />
        <div class="btn-row">
          <button onclick="selectAllVisible()">Select Visible</button>
          <button onclick="clearSelection()">Clear</button>
          <button class="primary" onclick="runSelected()">Run Selected</button>
          <button class="success" id="runSuiteBtn" onclick="runFullSuite()">Run All Suites</button>
        </div>
        <div class="btn-row" style="font-size:12px;color:var(--muted);">
          __RUNNER_OPTIONS__
        </div>
      </div>
      <div class="test-list" id="testList">Loading test suites...</div>
      <div class="card-header">
        <span>Queue & Recent Runs</span>
        <span id="queueSummary" style="font-size:12px;color:var(--muted);">Idle</span>
      </div>
      <div class="jobs-list" id="jobsList"></div>
    </div>

    <!-- Right Column: Live Browser Stream + Live Console Logs -->
    <div class="right-col">
      <div class="card">
        <div class="card-header">
          <span>__LIVE_VIEW_TITLE__</span>
          <div class="btn-row">
            __STREAM_CONTROLS__
            <button onclick="reloadVnc()">Reconnect View</button>
            <button onclick="fullscreenVnc()">Fullscreen</button>
          </div>
        </div>
        <div class="live-stage" id="liveStage">
          __LIVE_VIEW_HTML__
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <span id="activeJobTitle">Console Output</span>
          <div class="btn-row">
            <a id="reportLink" class="report-link" href="#" target="_blank" style="display:none;">Open Allure Report ↗</a>
            <button id="stopBtn" class="danger" onclick="stopActiveJob()" style="display:none;">Stop Run</button>
          </div>
        </div>
        <pre id="logBox">Select test cases on the left and click "Run Selected" or "Run All Suites".</pre>
      </div>
    </div>
  </div>

  <script>
    let suites = {};
    let defaultBaseUrl = "";
    let currentSuite = "all";
    let selectedTests = {};
    let activeJobId = null;
    let logOffset = 0;

    function escapeHtml(str) {
      return String(str || "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
    }

    function shortUrlHost(url) {
      if (!url) return "";
      try {
        return new URL(url).host;
      } catch {
        return url;
      }
    }

    function resetBaseUrl() {
      const el = document.getElementById("baseUrlInput");
      if (el) el.value = defaultBaseUrl;
    }

    async function loadSuites() {
      const res = await fetch("/api/suites");
      const data = await res.json();
      suites = data.suites;
      defaultBaseUrl = data.default_base_url || "";
      const baseEl = document.getElementById("baseUrlInput");
      if (baseEl && !baseEl.value.trim() && defaultBaseUrl) {
        baseEl.value = defaultBaseUrl;
      }
      for (const k of Object.keys(suites)) selectedTests[k] = new Set();
      renderTabs();
      renderTestList();
    }

    function renderTabs() {
      const el = document.getElementById("suiteTabs");
      el.innerHTML = "";
      for (const key of ["all", "core", "dms", "configurable", "report", "workflow"]) {
        const s = suites[key];
        if (!s) continue;
        const btn = document.createElement("button");
        btn.className = "tab" + (key === currentSuite ? " active" : "");
        btn.innerHTML = `${s.label}<br><span style="font-weight:400;opacity:0.8">(${s.tests.length})</span>`;
        btn.onclick = () => {
          currentSuite = key;
          updateSuiteButtonLabel();
          renderTabs();
          renderTestList();
        };
        el.appendChild(btn);
      }
      updateSuiteButtonLabel();
    }

    function updateSuiteButtonLabel() {
      const btn = document.getElementById("runSuiteBtn");
      if (btn) btn.textContent = currentSuite === "all" ? "Run All Suites" : "Run Full Suite";
    }

    function getFilteredTests() {
      const q = document.getElementById("searchBox").value.trim().toLowerCase();
      const list = (suites[currentSuite]?.tests) || [];
      return q ? list.filter(t => t.toLowerCase().includes(q)) : list;
    }

    function renderTestList() {
      const el = document.getElementById("testList");
      const list = getFilteredTests();
      el.innerHTML = "";
      if (!list.length) {
        el.innerHTML = '<div style="color:var(--muted);font-size:12px;">No matching test scripts.</div>';
        return;
      }
      const chosen = selectedTests[currentSuite];
      for (const name of list) {
        const label = document.createElement("label");
        label.className = "test-item";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = chosen.has(name);
        cb.onchange = () => cb.checked ? chosen.add(name) : chosen.delete(name);
        label.appendChild(cb);

        if (currentSuite === "all" && name.includes("/")) {
          const slashIdx = name.indexOf("/");
          const suitePrefix = name.slice(0, slashIdx);
          const fileName = name.slice(slashIdx + 1);
          const tag = document.createElement("span");
          tag.className = "suite-tag";
          tag.textContent = suitePrefix;
          const span = document.createElement("span");
          span.textContent = fileName;
          label.appendChild(tag);
          label.appendChild(span);
        } else {
          const span = document.createElement("span");
          span.textContent = name;
          label.appendChild(span);
        }
        el.appendChild(label);
      }
    }

    function selectAllVisible() {
      for (const t of getFilteredTests()) selectedTests[currentSuite].add(t);
      renderTestList();
    }

    function clearSelection() {
      selectedTests[currentSuite].clear();
      renderTestList();
    }

    async function enqueueJob(mode) {
      const tests = mode === "tests" ? Array.from(selectedTests[currentSuite]) : [];
      if (mode === "tests" && !tests.length) {
        alert("Select at least one test case first.");
        return;
      }
      const workersEl = document.getElementById("workersSelect");
      const headlessEl = document.getElementById("headlessChk");
      const baseUrlEl = document.getElementById("baseUrlInput");
      const workers = workersEl ? parseInt(workersEl.value || "1", 10) : 1;
      const headless = headlessEl ? Boolean(headlessEl.checked) : false;
      const base_url = baseUrlEl ? baseUrlEl.value.trim() : "";
      if (!base_url) {
        alert("Enter a Target Base URL first (e.g. https://customer.robo2mation.com).");
        if (baseUrlEl) baseUrlEl.focus();
        return;
      }
      const res = await fetch("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ suite: currentSuite, mode, tests, workers, headless, base_url })
      });
      if (!res.ok) {
        const err = await res.json();
        alert(err.detail || "Failed to queue job");
        return;
      }
      const job = await res.json();
      if (baseUrlEl && job.base_url) {
        baseUrlEl.value = job.base_url;
      }
      selectJob(job.job_id);
      refreshJobs();
    }

    function runSelected() { enqueueJob("tests"); }
    function runFullSuite() { enqueueJob("suite"); }

    function selectJob(jobId) {
      activeJobId = jobId;
      logOffset = 0;
      document.getElementById("logBox").textContent = "";
      pollActiveJob();
    }

    async function stopActiveJob() {
      if (!activeJobId) return;
      await fetch(`/api/jobs/${activeJobId}/stop`, { method: "POST" });
      refreshJobs();
      pollActiveJob();
    }

    async function refreshJobs() {
      const res = await fetch("/api/jobs");
      if (!res.ok) return;
      const { jobs } = await res.json();
      const el = document.getElementById("jobsList");
      el.innerHTML = "";

      const running = jobs.filter(j => j.status === "running").length;
      const queued = jobs.filter(j => j.status === "queued").length;
      document.getElementById("queueSummary").textContent =
        running ? `Running: ${running} | Queued: ${queued}` : (queued ? `Queued: ${queued}` : "Idle");

      if (!activeJobId && jobs.length) {
        selectJob(jobs[0].job_id);
      }

      for (const j of jobs) {
        const row = document.createElement("div");
        row.className = "job-row" + (j.job_id === activeJobId ? " selected" : "");
        row.onclick = () => selectJob(j.job_id);
        const suiteLabel = j.suite === "all" ? "ALL" : j.suite;
        const desc = j.mode === "suite" ? `${suiteLabel} (full suite)` : `${suiteLabel} (${j.tests.length} tests)`;
        const qInfo = j.queue_position ? ` #${j.queue_position}` : "";
        const hostTag = j.base_url ? ` • ${escapeHtml(shortUrlHost(j.base_url))}` : "";
        const stats = j.total_tests ? ` • ${j.passed_count}P/${j.blocked_count}B/${j.failed_count}F of ${j.total_tests}` : "";
        row.innerHTML = `
          <div>
            <strong>${escapeHtml(desc)}</strong>
            <div style="color:var(--muted);font-size:11px;">${escapeHtml(j.job_id)} • ${escapeHtml(j.created_at)}${hostTag}${j.duration_sec !== null ? ` • ${j.duration_sec}s` : ""}${stats}</div>
          </div>
          <span class="badge ${escapeHtml(j.status)}">${escapeHtml(j.status)}${escapeHtml(qInfo)}</span>
        `;
        el.appendChild(row);
      }
    }

    async function pollActiveJob() {
      if (!activeJobId) return;
      const res = await fetch(`/api/jobs/${activeJobId}?offset=${logOffset}`);
      if (!res.ok) return;
      const job = await res.json();

      const counts = job.total_tests
        ? ` • ${job.completed_tests}/${job.total_tests} (${job.passed_count} Pass, ${job.blocked_count} Blocked, ${job.failed_count} Fail)`
        : "";
      const hostInfo = job.base_url ? ` • ${shortUrlHost(job.base_url)}` : "";
      document.getElementById("activeJobTitle").textContent =
        `Job ${job.job_id} (${job.suite.toUpperCase()}${hostInfo} • ${job.status.toUpperCase()}${counts})`;

      const stopBtn = document.getElementById("stopBtn");
      stopBtn.style.display = (job.status === "running" || job.status === "queued") ? "inline-block" : "none";

      const reportLink = document.getElementById("reportLink");
      if (job.report_url) {
        reportLink.href = job.report_url;
        reportLink.style.display = "inline-block";
      } else {
        reportLink.style.display = "none";
      }

      if (job.new_logs && job.new_logs.length) {
        const box = document.getElementById("logBox");
        box.textContent += job.new_logs.join("\\n") + "\\n";
        box.scrollTop = box.scrollHeight;
        logOffset = job.next_offset;
      }
    }

    function reloadVnc() {
      __RELOAD_VNC_JS__
    }

    function fullscreenVnc() {
      const stage = document.getElementById("liveStage");
      if (document.fullscreenElement) {
        document.exitFullscreen();
      } else if (stage && stage.requestFullscreen) {
        stage.requestFullscreen();
      }
    }

    document.getElementById("searchBox").addEventListener("input", renderTestList);

    loadSuites();
    refreshJobs();
    setInterval(refreshJobs, 2500);
    setInterval(pollActiveJob, 1000);
  </script>
</body>
</html>
"""


def _render_dashboard_html() -> str:
    if USE_DOCKER_VNC:
        title = "Live Browser Execution (Docker noVNC)"
        controls = ""
        runner_options = (
            '<span>Mode: <strong>Docker noVNC Persistent Session</strong> (1 Worker, Live View)</span>'
        )
        viewer = '<iframe id="vncFrame" src="/vnc/?autoconnect=1&resize=scale&path=vnc/websockify"></iframe>'
        reload_js = 'document.getElementById("vncFrame").src = "/vnc/?autoconnect=1&resize=scale&path=vnc/websockify&t=" + Date.now();'
    else:
        title = "Live Browser Execution (Direct Screen Stream)"
        controls = (
            '<select id="streamSource" onchange="reloadVnc()" title="Capture Source">'
            '<option value="auto" selected>Auto (Test Browser)</option>'
            '<option value="monitor">Full Monitor</option>'
            '</select>'
            '<select id="streamQuality" onchange="reloadVnc()" title="Stream Sharpness">'
            '<option value="hd" selected>HD Sharp</option>'
            '<option value="ultra">Ultra (Native)</option>'
            '<option value="fast">Fast (720p)</option>'
            '</select>'
        )
        runner_options = (
            '<label style="display:flex;align-items:center;gap:4px;">Workers '
            '<select id="workersSelect" title="Parallel Chrome Workers">'
            '<option value="1" selected>1</option>'
            '<option value="2">2</option>'
            '<option value="3">3</option>'
            '<option value="4">4</option>'
            '</select></label>'
            '<label style="display:flex;align-items:center;gap:4px;cursor:pointer;">'
            '<input type="checkbox" id="headlessChk" /> Headless</label>'
        )
        viewer = '<img id="vncFrame" src="/live-screen?source=auto&quality=hd" alt="Live Browser Stream" />'
        reload_js = (
            'const src = document.getElementById("streamSource")?.value || "auto";'
            'const q = document.getElementById("streamQuality")?.value || "hd";'
            'document.getElementById("vncFrame").src = `/live-screen?source=${src}&quality=${q}&t=${Date.now()}`;'
        )

    return (
        DASHBOARD_TEMPLATE
        .replace("__LIVE_VIEW_TITLE__", title)
        .replace("__STREAM_CONTROLS__", controls)
        .replace("__RUNNER_OPTIONS__", runner_options)
        .replace("__LIVE_VIEW_HTML__", viewer)
        .replace("__RELOAD_VNC_JS__", reload_js)
    )


@app.get("/", response_class=HTMLResponse, dependencies=[Depends(verify_auth)])
def index(_request: Request):
    return _render_dashboard_html()