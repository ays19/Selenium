"""
Zero-modification bridge for integrating `workflow/SanityTestingWorkflow` (WF-TC002..WF-TC184)
into the unified Robo2mation CLI (`workflow/run_all.py`), Desktop GUI (`app_gui.py`),
and FastAPI Web Runner (`web_runner/web_app.py`).

Design guarantees:
- Never modifies any file inside `workflow/SanityTestingWorkflow/`.
- Fast AST-based test discovery (exact parity with `pytest --collect-only`, zero browser imports).
- Runs selected SanityTestingWorkflow tests in one isolated pytest subprocess with clean
  `sys.path` / `PYTHONPATH` / env isolation so `core/`, `pages/`, and `config.py` never
  collide with `dms/core/`, `dms/pages/`, or `workflow/pages/`.
- Streams real-time per-test start/done events via an external in-memory pytest plugin.
- Automatically emits Allure 2 results (`--alluredir`) when `allure-pytest` is available.
- Provides a temporary fallback workbook when running in workbook-less environments (e.g. Docker).
"""
from __future__ import annotations

import ast
import csv
from dataclasses import dataclass
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
from typing import Callable, Sequence
from urllib.parse import urlsplit, urlunsplit

SANITY_DIR_NAME = "SanityTestingWorkflow"
SANITY_REL_PREFIX = f"workflow/{SANITY_DIR_NAME}/"
EVENT_PREFIX = "__SANITY_EVT__:"

_TC_NUM_RE = re.compile(r"^(?:WF-TC|WF-?|TC)(\d+)$", re.IGNORECASE)
_ENV_STRIP_KEYS = (
    "SCREENSHOT_DIR",
    "RESULTS_DIR",
    "DOWNLOAD_DIR",
    "WORKBOOK_PATH",
    "HEADER_ROW",
    "COL_ID",
    "COL_STATUS",
    "COL_REMARKS",
)


@dataclass(frozen=True)
class SanityTestCase:
    tc_id: str          # e.g. "WF-TC002"
    suite_num: int      # e.g. 1
    suite_title: str    # e.g. "Category"
    file_name: str      # e.g. "test_01_category.py"
    func_name: str      # e.g. "test_create_category"
    nodeid: str         # e.g. "tests/test_01_category.py::test_create_category"
    rel_id: str         # e.g. "workflow/SanityTestingWorkflow/tests/test_01_category.py::test_create_category"
    web_name: str       # e.g. "wf002_create_category [test_01_category.py]"
    description: str    # e.g. "Category: Create Category"


def resolve_sanity_dir(
    app_dir: Path | None = None,
    bundle_dir: Path | None = None,
) -> Path | None:
    """Locate `workflow/SanityTestingWorkflow` across source and PyInstaller frozen layouts."""
    candidates: list[Path] = []
    if app_dir is not None:
        candidates.append(Path(app_dir) / "workflow" / SANITY_DIR_NAME)
        candidates.append(Path(app_dir) / SANITY_DIR_NAME)
    if bundle_dir is not None:
        candidates.append(Path(bundle_dir) / "workflow" / SANITY_DIR_NAME)
        candidates.append(Path(bundle_dir) / SANITY_DIR_NAME)
    here = Path(__file__).resolve().parent
    candidates.append(here / SANITY_DIR_NAME)
    candidates.append(here.parent / "workflow" / SANITY_DIR_NAME)

    seen: set[str] = set()
    for cand in candidates:
        key = os.path.normcase(str(cand))
        if key in seen:
            continue
        seen.add(key)
        if (cand / "tests").is_dir() and (cand / "conftest.py").is_file():
            return cand.resolve()
    return None


def _load_suite_registry(sanity_dir: Path) -> dict[int, tuple[str, str]]:
    """Read TEST_SUITES from `tests/conftest.py` using AST (no runtime imports)."""
    conftest = sanity_dir / "tests" / "conftest.py"
    suites: dict[int, tuple[str, str]] = {}
    if conftest.is_file():
        try:
            tree = ast.parse(conftest.read_text(encoding="utf-8", errors="replace"))
            for node in tree.body:
                if isinstance(node, ast.Assign) and any(
                    getattr(t, "id", "") == "TEST_SUITES" for t in node.targets
                ):
                    raw = ast.literal_eval(node.value)
                    if isinstance(raw, dict):
                        suites = {int(k): (str(v[0]), str(v[1])) for k, v in raw.items()}
                    break
        except Exception:
            suites = {}

    tests_dir = sanity_dir / "tests"
    known_files = {fname for fname, _ in suites.values()}
    next_num = (max(suites) + 1) if suites else 1
    if tests_dir.is_dir():
        for p in sorted(tests_dir.glob("test_*.py")):
            if p.name not in known_files:
                title = p.stem.replace("test_", "").replace("_", " ").title()
                suites[next_num] = (p.name, title)
                next_num += 1
    return suites


def _pretty_func_label(func_name: str) -> str:
    """Turn `test_add_show_hide_condition` into `Add Show Hide Condition`."""
    body = func_name[5:] if func_name.startswith("test_") else func_name
    acronyms = {"sla": "SLA", "api": "API", "hod": "HOD", "ai": "AI", "eform": "eForm", "pdf": "PDF"}
    words = []
    for part in body.split("_"):
        if not part:
            continue
        low = part.lower()
        words.append(acronyms.get(low, part.capitalize()))
    return " ".join(words)


def _tc_sort_key(tc_id: str) -> tuple[int, str]:
    m = re.search(r"(\d+)", tc_id)
    return (int(m.group(1)) if m else 999999, tc_id)


def _wf_short_prefix(tc_id: str) -> str:
    m = re.search(r"(\d+)", tc_id)
    if m:
        return f"wf{int(m.group(1)):03d}"
    return tc_id.lower().replace("-", "_")


def _extract_tc_ids_from_func(node: ast.FunctionDef, src: str) -> list[str]:
    ids: list[str] = []
    for dec in node.decorator_list:
        if not isinstance(dec, ast.Call):
            continue
        func = dec.func
        is_tc_mark = (
            isinstance(func, ast.Attribute)
            and func.attr == "tc"
            and isinstance(func.value, ast.Attribute)
            and func.value.attr == "mark"
        )
        if not is_tc_mark:
            seg = ast.get_source_segment(src, dec) or ""
            is_tc_mark = "mark.tc" in seg
        if not is_tc_mark:
            continue
        for arg in dec.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                ids.append(arg.value.strip().upper())
    return ids


def discover_sanity_tests(
    sanity_dir: Path | None = None,
    *,
    app_dir: Path | None = None,
    bundle_dir: Path | None = None,
) -> list[SanityTestCase]:
    """
    Discover all collectible pytest test cases in `workflow/SanityTestingWorkflow/tests/`.
    Matches Python's module binding semantics (last def wins on duplicate function names)
    so the discovered list matches `pytest --collect-only` 1-to-1.
    """
    root = sanity_dir or resolve_sanity_dir(app_dir=app_dir, bundle_dir=bundle_dir)
    if root is None or not (root / "tests").is_dir():
        return []

    suites = _load_suite_registry(root)
    tests_dir = root / "tests"
    discovered: list[SanityTestCase] = []

    for suite_num in sorted(suites):
        file_name, suite_title = suites[suite_num]
        file_path = tests_dir / file_name
        if not file_path.is_file():
            continue
        try:
            src = file_path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(src, filename=str(file_path))
        except Exception:
            continue

        # Preserve first-seen order while keeping the last definition's metadata (matches Python)
        order: list[str] = []
        by_name: dict[str, list[str]] = {}
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                if node.name not in by_name:
                    order.append(node.name)
                by_name[node.name] = _extract_tc_ids_from_func(node, src)

        for func_name in order:
            tc_ids = by_name.get(func_name) or []
            tc_id = tc_ids[0] if tc_ids else f"WF-SANITY-{suite_num:02d}-{func_name}"
            nodeid = f"tests/{file_name}::{func_name}"
            rel_id = f"{SANITY_REL_PREFIX}{nodeid}"
            short_body = func_name[5:] if func_name.startswith("test_") else func_name
            web_name = f"{_wf_short_prefix(tc_id)}_{short_body} [{file_name}]"
            desc = f"{suite_title}: {_pretty_func_label(func_name)}"
            discovered.append(
                SanityTestCase(
                    tc_id=tc_id,
                    suite_num=suite_num,
                    suite_title=suite_title,
                    file_name=file_name,
                    func_name=func_name,
                    nodeid=nodeid,
                    rel_id=rel_id,
                    web_name=web_name,
                    description=desc,
                )
            )

    return discovered


def is_sanity_ref(ref: str) -> bool:
    norm = (ref or "").replace("\\", "/")
    return norm.startswith(SANITY_REL_PREFIX) or f"/{SANITY_DIR_NAME}/" in norm


def rel_id_to_nodeid(rel_id: str) -> str:
    norm = (rel_id or "").replace("\\", "/")
    if norm.startswith(SANITY_REL_PREFIX):
        return norm[len(SANITY_REL_PREFIX):]
    marker = f"/{SANITY_DIR_NAME}/"
    if marker in norm:
        return norm.split(marker, 1)[1]
    return norm


def gui_test_entries(
    app_dir: Path | None = None,
    bundle_dir: Path | None = None,
) -> list[tuple[str, str, str]]:
    """Return `[(tc_id, rel_id, description), ...]` ready for `app_gui.MODULES['Workflow']['tests']`."""
    cases = discover_sanity_tests(app_dir=app_dir, bundle_dir=bundle_dir)
    return [(c.tc_id, c.rel_id, c.description) for c in cases]


def web_test_map(
    app_dir: Path | None = None,
    bundle_dir: Path | None = None,
) -> dict[str, SanityTestCase]:
    """Return `{web_name: SanityTestCase}` in execution order for `web_runner/web_app.py`."""
    cases = discover_sanity_tests(app_dir=app_dir, bundle_dir=bundle_dir)
    return {c.web_name: c for c in cases}


def _parse_tc_num(token: str) -> int | None:
    m = _TC_NUM_RE.match(token.strip())
    return int(m.group(1)) if m else None


def filter_sanity_tests(
    filters: Sequence[str],
    sanity_dir: Path | None = None,
) -> list[SanityTestCase]:
    """
    Filter SanityTestingWorkflow tests by CLI tokens.
    Supported patterns:
      - empty -> all tests
      - 'sanity' -> all SanityTestingWorkflow tests
      - TC IDs or prefixes: 'wf002', 'WF-TC002', 'wf01', 'WF-TC01'
      - TC ranges: 'WF-TC002:WF-TC010', 'wf002:wf010'
      - Test file / suite / function prefixes: 'test_01_category', 'test_01', 'category', 'test_create_category'
      - Full nodeid or rel_id
    """
    all_cases = discover_sanity_tests(sanity_dir=sanity_dir)
    if not filters:
        return all_cases

    selected: list[SanityTestCase] = []
    seen: set[str] = set()

    for raw in filters:
        tok = (raw or "").strip()
        if not tok:
            continue
        low = tok.lower().replace("\\", "/")

        if low in ("sanity", "sanitytestingworkflow"):
            for c in all_cases:
                if c.nodeid not in seen:
                    seen.add(c.nodeid)
                    selected.append(c)
            continue

        # Range: WF-TC002:WF-TC010 or wf002:wf010
        if ":" in tok and "::" not in tok:
            left, right = tok.split(":", 1)
            lo = _parse_tc_num(left)
            hi = _parse_tc_num(right)
            if lo is not None and hi is not None:
                if lo > hi:
                    lo, hi = hi, lo
                for c in all_cases:
                    num = _parse_tc_num(c.tc_id)
                    if num is not None and lo <= num <= hi and c.nodeid not in seen:
                        seen.add(c.nodeid)
                        selected.append(c)
                continue

        # Match individual tests
        for c in all_cases:
            if c.nodeid in seen:
                continue
            wf_short = _wf_short_prefix(c.tc_id)  # e.g. wf002
            tc_low = c.tc_id.lower()              # e.g. wf-tc002
            file_low = c.file_name.lower()        # e.g. test_01_category.py
            stem_low = Path(c.file_name).stem.lower()
            func_low = c.func_name.lower()
            suite_low = c.suite_title.lower()
            node_low = c.nodeid.lower()
            rel_low = c.rel_id.lower()
            web_low = c.web_name.lower()

            matched = (
                low == tc_low
                or low == wf_short
                or low == node_low
                or low == rel_low
                or low == web_low
                or wf_short.startswith(low)
                or tc_low.startswith(low)
                or file_low.startswith(low)
                or stem_low == low
                or func_low.startswith(low)
                or (len(low) >= 4 and suite_low.startswith(low))
            )
            if matched:
                seen.add(c.nodeid)
                selected.append(c)

    # Preserve canonical execution order
    order_idx = {c.nodeid: idx for idx, c in enumerate(all_cases)}
    selected.sort(key=lambda c: order_idx.get(c.nodeid, 999999))
    return selected


# =============================================================================
# Subprocess Entrypoint (Clean sys.path + Live Pytest Plugin)
# =============================================================================

def _clean_pythonpath(raw_pp: str, sanity_dir: Path) -> str:
    """Remove parent `dms/` and `dms/workflow/` dirs so `core`/`pages`/`config` resolve cleanly."""
    workflow_dir = sanity_dir.parent.resolve()
    dms_dir = workflow_dir.parent.resolve()
    blocked = {
        os.path.normcase(str(workflow_dir)),
        os.path.normcase(str(dms_dir)),
    }
    kept = [str(sanity_dir.resolve())]
    for entry in (raw_pp or "").split(os.pathsep):
        e = entry.strip()
        if not e:
            continue
        try:
            norm = os.path.normcase(str(Path(e).resolve()))
        except Exception:
            norm = os.path.normcase(e)
        if norm in blocked or norm == os.path.normcase(str(sanity_dir.resolve())):
            continue
        kept.append(e)
    return os.pathsep.join(kept)


def _create_temp_workbook(tc_ids: Sequence[str]) -> Path:
    """Create a minimal valid workbook for workbook-less environments (e.g. Docker)."""
    import openpyxl

    fd, tmp_name = tempfile.mkstemp(prefix="sanity_wf_fallback_", suffix=".xlsx")
    os.close(fd)
    path = Path(tmp_name)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Workflow"
    ws.cell(4, 1, "Test Case ID")
    ws.cell(4, 2, "Status")
    ws.cell(4, 3, "Remarks")
    for idx, tc_id in enumerate(tc_ids, start=5):
        ws.cell(idx, 1, tc_id)
    wb.save(path)
    wb.close()
    return path


def _workbook_has_workflow_sheet(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True)
        try:
            return "Workflow" in wb.sheetnames
        finally:
            wb.close()
    except Exception:
        return False


def _read_dotenv_keys(env_path: Path) -> dict[str, str]:
    vals: dict[str, str] = {}
    if not env_path.is_file():
        return vals
    for raw in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def _normalize_base_url(raw: str) -> str:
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


def _extract_short_error(report) -> str:
    """Extract a concise one-line error/assertion summary from a pytest TestReport."""
    longrepr = getattr(report, "longrepr", None)
    if longrepr is None:
        return ""
    if isinstance(longrepr, tuple) and len(longrepr) >= 3:
        return str(longrepr[2]).strip()[:300]
    text = getattr(report, "longreprtext", "") or str(longrepr)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for ln in reversed(lines):
        if ln.startswith("E   "):
            return ln[4:].strip()[:300]
    for ln in reversed(lines):
        if "AssertionError" in ln or "ActionError" in ln or "Error:" in ln or "Exception:" in ln:
            return ln[:300]
    return (lines[-1] if lines else "")[:300]


def _tail_text(text: str, max_lines: int = 8) -> str:
    lines = [ln.rstrip() for ln in (text or "").splitlines() if ln.strip()]
    return "\n".join(lines[-max_lines:])


class _LivePytestPlugin:
    """External pytest plugin that streams per-test start/done JSON events without editing conftest.py."""

    def __init__(
        self,
        emit_fn: Callable[[dict], None],
        nodeid_to_meta: dict[str, SanityTestCase],
    ) -> None:
        self._emit = emit_fn
        self._meta = nodeid_to_meta
        self._state: dict[str, dict] = {}

    def _rel_id_for(self, nodeid: str) -> str:
        norm = nodeid.replace("\\", "/")
        meta = self._meta.get(norm)
        return meta.rel_id if meta else f"{SANITY_REL_PREFIX}{norm}"

    def _tc_id_for(self, nodeid: str) -> str:
        norm = nodeid.replace("\\", "/")
        meta = self._meta.get(norm)
        return meta.tc_id if meta else norm

    def pytest_runtest_logstart(self, nodeid, location):
        norm = str(nodeid).replace("\\", "/")
        self._state[norm] = {
            "started": time.monotonic(),
            "status": None,
            "raw_tc_status": None,
            "actual": "",
            "log_tail": "",
        }
        self._emit(
            {
                "type": "start",
                "nodeid": norm,
                "script": self._rel_id_for(norm),
                "tc_id": self._tc_id_for(norm),
            }
        )

    def pytest_runtest_logreport(self, report):
        norm = str(report.nodeid).replace("\\", "/")
        st = self._state.setdefault(
            norm,
            {
                "started": time.monotonic(),
                "status": None,
                "raw_tc_status": None,
                "actual": "",
                "log_tail": "",
            },
        )
        props = dict(getattr(report, "user_properties", []) or [])
        tc_status = props.get("tc_status")
        if tc_status:
            st["raw_tc_status"] = str(tc_status).upper()

        if report.when == "setup":
            if report.skipped:
                st["status"] = "blocked"
                st["actual"] = _extract_short_error(report) or (st["raw_tc_status"] or "Skipped")
            elif report.failed:
                st["status"] = "fail"
                st["actual"] = _extract_short_error(report) or "Setup failed"
                st["log_tail"] = _tail_text(getattr(report, "longreprtext", "") or str(report.longrepr), 8)
        elif report.when == "call":
            if report.passed:
                st["status"] = "pass"
            elif report.skipped:
                st["status"] = "blocked"
                st["actual"] = _extract_short_error(report) or "Skipped"
            else:
                st["status"] = "fail"
                st["actual"] = _extract_short_error(report) or "Failed"
                st["log_tail"] = _tail_text(getattr(report, "longreprtext", "") or str(report.longrepr), 8)
        elif report.when == "teardown":
            if report.failed and st["status"] in (None, "pass"):
                st["status"] = "fail"
                st["actual"] = _extract_short_error(report) or "Teardown failed"
                st["log_tail"] = _tail_text(getattr(report, "longreprtext", "") or str(report.longrepr), 8)

    def pytest_runtest_logfinish(self, nodeid, location):
        norm = str(nodeid).replace("\\", "/")
        st = self._state.pop(norm, None) or {}
        elapsed = max(0.0, time.monotonic() - float(st.get("started", time.monotonic())))
        final_status = st.get("status") or "fail"
        raw_tc = st.get("raw_tc_status") or ""
        if raw_tc in ("BLOCKED", "MANUAL", "SKIPPED"):
            final_status = "blocked"
        elif raw_tc == "PASS":
            final_status = "pass"
        elif raw_tc in ("FAIL", "ERROR"):
            final_status = "fail"

        self._emit(
            {
                "type": "done",
                "nodeid": norm,
                "script": self._rel_id_for(norm),
                "tc_id": self._tc_id_for(norm),
                "status": final_status,
                "raw_tc_status": raw_tc or final_status.upper(),
                "duration": round(elapsed, 2),
                "actual": (st.get("actual") or "")[:300],
                "log_tail": "" if final_status == "pass" else (st.get("log_tail") or ""),
            }
        )

    def pytest_sessionfinish(self, session, exitstatus):
        rep = getattr(session.config, "_tc_reporter", None)
        if rep is not None:
            self._emit(
                {
                    "type": "session_summary",
                    "csv_path": str(rep.csv_path),
                    "xlsx_path": str(rep.xlsx_path),
                    "summary": rep.summary(),
                    "exitstatus": int(exitstatus),
                }
            )


def run_pytest_child_entrypoint(
    sanity_dir: Path,
    headless: bool,
    allure_dir: str,
    nodeids: Sequence[str],
    excel_fallback: str = "",
) -> int:
    """
    Execute inside an isolated subprocess (or frozen `--worker-sanity-pytest` child).
    Runs `pytest.main(...)` with `cwd=sanity_dir` and zero modifications to SanityTestingWorkflow.
    """
    sanity_dir = Path(sanity_dir).resolve()
    if not sanity_dir.is_dir():
        sys.stderr.write(f"[sanity_bridge] SanityTestingWorkflow directory not found: {sanity_dir}\n")
        return 1

    # Duplicate fd 1 BEFORE pytest starts fd-level stdout capture so live JSON events stream immediately.
    try:
        raw_fd = os.dup(1)
        event_stream = os.fdopen(raw_fd, "w", encoding="utf-8", buffering=1)
    except Exception:
        event_stream = sys.__stdout__ or sys.stdout

    emit_lock = threading.Lock()

    def _emit(payload: dict) -> None:
        line = "\n" + EVENT_PREFIX + json.dumps(payload, ensure_ascii=False) + "\n"
        with emit_lock:
            event_stream.write(line)
            event_stream.flush()

    # Discover metadata BEFORE touching sys.path
    discovered = discover_sanity_tests(sanity_dir=sanity_dir)
    nodeid_to_meta = {c.nodeid: c for c in discovered}

    # Sanitize sys.path so `config`, `core.*`, and `pages.*` resolve strictly to SanityTestingWorkflow
    workflow_dir = sanity_dir.parent.resolve()
    dms_dir = workflow_dir.parent.resolve()
    blocked_paths = {
        os.path.normcase(str(workflow_dir)),
        os.path.normcase(str(dms_dir)),
    }
    cleaned_sys_path = [str(sanity_dir)]
    for p in list(sys.path):
        if not p:
            continue
        try:
            norm = os.path.normcase(str(Path(p).resolve()))
        except Exception:
            norm = os.path.normcase(p)
        if norm in blocked_paths or norm == os.path.normcase(str(sanity_dir)):
            continue
        cleaned_sys_path.append(p)
    sys.path[:] = cleaned_sys_path

    # Clear any pre-loaded colliding module names if running from frozen exe
    for mod_prefix in ("config", "core", "pages", "common"):
        for mod_name in list(sys.modules):
            if mod_name == mod_prefix or mod_name.startswith(mod_prefix + "."):
                sys.modules.pop(mod_name, None)

    os.chdir(str(sanity_dir))

    # Sanitize environment variables so dms/.env does not override SanityTestingWorkflow defaults
    for key in _ENV_STRIP_KEYS:
        os.environ.pop(key, None)

    os.environ["SHEET_NAME"] = "Workflow"
    os.environ["HEADLESS"] = "true" if headless else "false"

    # Check SanityTestingWorkflow/.env for workbook & credentials; provide safe fallbacks for Docker/CI
    sanity_env = _read_dotenv_keys(sanity_dir / ".env")

    # Honor caller-supplied BASE_URL (from GUI, Web Runner, CLI --base-url, or OS env).
    # When pointing at a different customer host than SanityTestingWorkflow/.env, also align
    # BASE_URL_MASTER_TABLE unless the caller explicitly configured BASE_URL_MASTER_TABLE.
    raw_env_base = os.environ.get("BASE_URL")
    if raw_env_base is not None and not raw_env_base.strip():
        os.environ.pop("BASE_URL", None)
        raw_env_base = None
    if raw_env_base:
        norm_env_base = _normalize_base_url(raw_env_base)
        if norm_env_base:
            os.environ["BASE_URL"] = norm_env_base
            sanity_default_base = _normalize_base_url(sanity_env.get("BASE_URL", ""))
            raw_mt = (os.environ.get("BASE_URL_MASTER_TABLE") or "").strip()
            if not raw_mt and sanity_default_base and norm_env_base != sanity_default_base:
                os.environ["BASE_URL_MASTER_TABLE"] = norm_env_base
            elif raw_mt:
                os.environ["BASE_URL_MASTER_TABLE"] = _normalize_base_url(raw_mt)

    env_wb_raw = sanity_env.get("WORKBOOK_PATH", "")
    native_wb = (sanity_dir / env_wb_raw).resolve() if env_wb_raw else (sanity_dir / "input" / "workbook.xlsx")

    temp_wb: Path | None = None
    if not _workbook_has_workflow_sheet(native_wb):
        # Try any xlsx in SanityTestingWorkflow/input, then caller's EXCEL_PATH, then a temporary workbook
        chosen_wb: Path | None = None
        input_dir = sanity_dir / "input"
        if input_dir.is_dir():
            for cand in sorted(input_dir.glob("*.xlsx")):
                if _workbook_has_workflow_sheet(cand):
                    chosen_wb = cand.resolve()
                    break
        if chosen_wb is None and excel_fallback:
            fb = Path(excel_fallback)
            if _workbook_has_workflow_sheet(fb):
                chosen_wb = fb.resolve()
        if chosen_wb is None:
            temp_wb = _create_temp_workbook([c.tc_id for c in discovered])
            chosen_wb = temp_wb
        os.environ["WORKBOOK_PATH"] = str(chosen_wb)

    # Credential fallback ONLY when neither SanityTestingWorkflow/.env nor OS env defines ROLE_ADMIN_USER
    if not os.environ.get("ROLE_ADMIN_USER") and not sanity_env.get("ROLE_ADMIN_USER"):
        fb_user = os.environ.get("WORKFLOW_ADMIN_USERNAME") or os.environ.get("ADMIN_USERNAME") or ""
        fb_pass = os.environ.get("WORKFLOW_ADMIN_PASSWORD") or os.environ.get("ADMIN_PASSWORD") or ""
        if fb_user and fb_pass:
            os.environ["ROLE_ADMIN_USER"] = fb_user
            os.environ["ROLE_ADMIN_PASS"] = fb_pass

    if not os.environ.get("LOGIN_PATH") and not sanity_env.get("LOGIN_PATH"):
        os.environ["LOGIN_PATH"] = "/login"

    # Build pytest arguments
    pytest_args = [
        "-c",
        str(sanity_dir / "pytest.ini"),
        f"--rootdir={sanity_dir}",
        "--no-header",
    ]
    if allure_dir and importlib.util.find_spec("allure_pytest") is not None:
        Path(allure_dir).mkdir(parents=True, exist_ok=True)
        pytest_args.extend(["--alluredir", str(allure_dir)])

    target_nodeids = list(nodeids) if nodeids else [c.nodeid for c in discovered]
    pytest_args.extend(target_nodeids)

    import pytest

    plugin = _LivePytestPlugin(_emit, nodeid_to_meta)
    try:
        rc = int(pytest.main(pytest_args, plugins=[plugin]))
    finally:
        if temp_wb is not None:
            try:
                temp_wb.unlink(missing_ok=True)
            except OSError:
                pass
        if event_stream not in (sys.stdout, sys.__stdout__):
            try:
                event_stream.flush()
                event_stream.close()
            except Exception:
                pass
    return rc


# =============================================================================
# Parent-Side Runner (used by workflow/run_all.py and gui_worker.py)
# =============================================================================

@dataclass
class SanityRunResult:
    results: list[dict]          # per-test records: {rel_id, tc_id, status, raw_tc_status, duration, actual, screenshot, log_tail}
    return_code: int
    csv_path: str = ""
    xlsx_path: str = ""
    summary: str = ""
    raw_output: str = ""


def _read_detail_csv(csv_path: str) -> dict[str, dict]:
    """Read `detail_<run_id>.csv` produced by SanityTestingWorkflow Reporter -> `{tc_id: row_dict}`."""
    rows: dict[str, dict] = {}
    if not csv_path or not Path(csv_path).is_file():
        return rows
    try:
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                tc_id = (row.get("tc_id") or "").strip().upper()
                if tc_id:
                    rows[tc_id] = row
    except Exception:
        pass
    return rows


def run_sanity_batch(
    rel_ids: Sequence[str],
    *,
    headless: bool = False,
    allure_dir: Path | str | None = None,
    excel_fallback: str = "",
    app_dir: Path | None = None,
    bundle_dir: Path | None = None,
    log_dir: Path | None = None,
    on_event: Callable[[dict], None] | None = None,
) -> SanityRunResult:
    """
    Run selected SanityTestingWorkflow tests in a single isolated pytest subprocess.
    Streams live `start` / `done` events to `on_event` and returns structured results
    suitable for both terminal reporting and batched main-Excel merging.
    """
    sanity_dir = resolve_sanity_dir(app_dir=app_dir, bundle_dir=bundle_dir)
    if sanity_dir is None:
        msg = "SanityTestingWorkflow directory not found under workflow/."
        if on_event:
            on_event({"type": "info", "message": f"[SanityWorkflow] ERROR: {msg}"})
        return SanityRunResult(results=[], return_code=1, raw_output=msg)

    discovered = discover_sanity_tests(sanity_dir=sanity_dir)
    by_rel = {c.rel_id: c for c in discovered}
    by_node = {c.nodeid: c for c in discovered}

    ordered_cases: list[SanityTestCase] = []
    seen_nodes: set[str] = set()
    for ref in rel_ids:
        norm = ref.replace("\\", "/")
        case = by_rel.get(norm) or by_node.get(rel_id_to_nodeid(norm))
        if case is not None and case.nodeid not in seen_nodes:
            seen_nodes.add(case.nodeid)
            ordered_cases.append(case)

    if not ordered_cases:
        return SanityRunResult(results=[], return_code=0)

    nodeids = [c.nodeid for c in ordered_cases]
    allure_str = str(Path(allure_dir).resolve()) if allure_dir else ""
    excel_str = str(excel_fallback or os.environ.get("EXCEL_PATH", "") or "")

    if getattr(sys, "frozen", False):
        cmd = [
            sys.executable,
            "--worker-sanity-pytest",
            str(sanity_dir),
            "1" if headless else "0",
            allure_str,
            excel_str,
            *nodeids,
        ]
    else:
        cmd = [
            sys.executable,
            "-u",
            str(Path(__file__).resolve()),
            "--run-pytest",
            str(sanity_dir),
            "1" if headless else "0",
            allure_str,
            excel_str,
            *nodeids,
        ]

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONPATH"] = _clean_pythonpath(env.get("PYTHONPATH", ""), sanity_dir)

    no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    raw_lines: list[str] = []
    done_by_rel: dict[str, dict] = {}
    session_meta: dict[str, str] = {}

    if on_event:
        on_event(
            {
                "type": "info",
                "message": (
                    f"[Workflow / SanityTestingWorkflow] Single-session pytest mode "
                    f"({len(ordered_cases)} test(s), headless={headless})"
                ),
            }
        )

    proc = subprocess.Popen(
        cmd,
        cwd=str(sanity_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=no_win,
    )

    assert proc.stdout is not None
    for raw_line in proc.stdout:
        line = raw_line.rstrip("\r\n")
        if EVENT_PREFIX in line:
            before, after = line.split(EVENT_PREFIX, 1)
            if before.strip():
                raw_lines.append(before)
            try:
                evt = json.loads(after)
            except json.JSONDecodeError:
                raw_lines.append(line)
                continue
            etype = evt.get("type")
            if etype == "session_summary":
                session_meta["csv_path"] = str(evt.get("csv_path") or "")
                session_meta["xlsx_path"] = str(evt.get("xlsx_path") or "")
                session_meta["summary"] = str(evt.get("summary") or "")
            elif etype == "done":
                sc = str(evt.get("script") or "")
                done_by_rel[sc] = evt
                if on_event:
                    on_event(evt)
            elif etype == "start":
                if on_event:
                    on_event(evt)
        else:
            raw_lines.append(line)

    rc = proc.wait()
    full_output = "\n".join(raw_lines)

    # Enrich results with screenshot + exact detail from SanityTestingWorkflow's CSV
    csv_rows = _read_detail_csv(session_meta.get("csv_path", ""))
    final_results: list[dict] = []

    for case in ordered_cases:
        evt = done_by_rel.get(case.rel_id)
        csv_row = csv_rows.get(case.tc_id.upper(), {})

        if evt is not None:
            st = str(evt.get("status") or "fail").lower()
            raw_st = str(evt.get("raw_tc_status") or st.upper()).upper()
            dur = float(evt.get("duration") or 0.0)
            actual = str(csv_row.get("detail") or evt.get("actual") or "").strip()
            log_tail = str(evt.get("log_tail") or "")
        else:
            # Test never ran (e.g. pytest aborted early on config/setup error)
            st = "fail"
            raw_st = "ERROR"
            dur = 0.0
            actual = _tail_text(full_output, 3) or f"pytest exited early (code {rc})"
            log_tail = _tail_text(full_output, 8)
            if on_event:
                on_event(
                    {
                        "type": "done",
                        "script": case.rel_id,
                        "tc_id": case.tc_id,
                        "status": st,
                        "duration": 0.0,
                        "actual": actual[:240],
                        "log_tail": log_tail,
                    }
                )

        if not actual:
            actual = "Passed" if st == "pass" else raw_st

        screenshot = str(csv_row.get("screenshot") or "").strip()
        if screenshot and not Path(screenshot).is_file():
            screenshot = ""

        # Save or clean per-test failure log
        if log_dir is not None:
            stem = f"{_wf_short_prefix(case.tc_id)}_{case.func_name}"
            log_path = Path(log_dir) / f"{stem}.log"
            if st == "pass":
                log_path.unlink(missing_ok=True)
            else:
                Path(log_dir).mkdir(parents=True, exist_ok=True)
                log_content = f"Test: {case.tc_id} ({case.nodeid})\nStatus: {raw_st}\nDetail: {actual}\n"
                if log_tail:
                    log_content += f"\n--- Traceback / Tail ---\n{log_tail}\n"
                log_path.write_text(log_content, encoding="utf-8", errors="replace")

        final_results.append(
            {
                "rel_id": case.rel_id,
                "nodeid": case.nodeid,
                "tc_id": case.tc_id,
                "func_name": case.func_name,
                "file_name": case.file_name,
                "status": st,
                "raw_tc_status": raw_st,
                "duration": dur,
                "actual": actual,
                "screenshot": screenshot,
                "log_tail": log_tail,
            }
        )

    if session_meta.get("xlsx_path") and on_event:
        on_event(
            {
                "type": "info",
                "message": f"[SanityTestingWorkflow] Native report: {session_meta['xlsx_path']}",
            }
        )

    has_failure = any(r["status"] not in ("pass", "blocked") for r in final_results)
    return SanityRunResult(
        results=final_results,
        return_code=1 if (has_failure or (rc not in (0, 5))) else 0,
        csv_path=session_meta.get("csv_path", ""),
        xlsx_path=session_meta.get("xlsx_path", ""),
        summary=session_meta.get("summary", ""),
        raw_output=full_output,
    )


def to_workflow_outcomes(sanity_results: Sequence[dict]) -> list:
    """Convert `SanityRunResult.results` into `workflow.common.TestOutcome` objects for main Excel batch."""
    from workflow import common as wf_common

    outcomes = []
    for r in sanity_results:
        st = r["status"]
        raw_st = r.get("raw_tc_status", "")
        if st == "pass":
            status, excel_status = "passed", "Pass"
        elif st == "blocked":
            status, excel_status = "skipped", "Blocked"
        elif raw_st == "ERROR":
            status, excel_status = "broken", "Fail"
        else:
            status, excel_status = "failed", "Fail"

        shots = [r["screenshot"]] if r.get("screenshot") else []
        outcomes.append(
            wf_common.TestOutcome(
                test_case_id=r["tc_id"],
                status=status,
                excel_status=excel_status,
                actual=r.get("actual") or excel_status,
                shot_paths=shots,
                duration_s=float(r.get("duration") or 0.0),
            )
        )
    return outcomes


def _cli_main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) >= 5 and args[0] == "--run-pytest":
        sanity_dir = Path(args[1])
        headless = args[2].strip().lower() in ("1", "true", "yes", "on")
        allure_dir = args[3]
        excel_fallback = args[4]
        nodeids = args[5:]
        return run_pytest_child_entrypoint(
            sanity_dir=sanity_dir,
            headless=headless,
            allure_dir=allure_dir,
            nodeids=nodeids,
            excel_fallback=excel_fallback,
        )
    if len(args) >= 1 and args[0] == "--list":
        cases = discover_sanity_tests()
        for c in cases:
            print(f"{c.tc_id}\t{c.nodeid}\t{c.description}")
        print(f"Total: {len(cases)}")
        return 0
    print("Usage: python sanity_bridge.py --list | --run-pytest <dir> <0|1> <allure_dir> <excel> [nodeids...]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(_cli_main())
