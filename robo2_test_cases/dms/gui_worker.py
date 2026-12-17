"""
High-speed persistent-browser module worker for app_gui.py and Robo2mation_Runner.exe.

Runs selected tests for a module (DMS, Report, Configurable, Workflow) using the exact same
persistent Chrome sessions, cookie/session reuse, parallel worker pools, and single-pass
batched Excel reporting as the terminal `run_all.py` runners — while streaming structured
`__GUI_EVT__:<json>` progress events back to the desktop GUI in real time.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import contextlib
import importlib
import importlib.util
import io
import json
import os
from pathlib import Path
import queue
import runpy
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback

EVENT_PREFIX = "__GUI_EVT__:"
_EMIT_LOCK = threading.Lock()
_REAL_STDOUT = sys.stdout
_THREAD_BUF = threading.local()


class _ThreadStdoutRouter:
    """Route print() inside each worker thread to its own StringIO buffer."""

    def __init__(self, fallback):
        self._fallback = fallback

    def write(self, data: str) -> int:
        buf = getattr(_THREAD_BUF, "buf", None)
        if buf is not None:
            return buf.write(data)
        return self._fallback.write(data)

    def flush(self) -> None:
        buf = getattr(_THREAD_BUF, "buf", None)
        if buf is not None:
            buf.flush()
        else:
            self._fallback.flush()

    def isatty(self) -> bool:
        return False


def emit_event(payload: dict) -> None:
    """Write one thread-safe JSON event line directly to the real stdout pipe."""
    line = EVENT_PREFIX + json.dumps(payload, ensure_ascii=False) + "\n"
    with _EMIT_LOCK:
        _REAL_STDOUT.write(line)
        _REAL_STDOUT.flush()


def _status_from_outcome(outcome_status: str) -> str:
    low = (outcome_status or "").strip().lower()
    if low == "passed":
        return "pass"
    if low == "skipped":
        return "blocked"
    return "fail"


def _resolve_script(rel_script: str, app_dir: Path, bundle_dir: Path) -> Path | None:
    file_part = rel_script.split("::", 1)[0] if "::" in rel_script else rel_script
    for base in (app_dir, bundle_dir):
        cand = base / file_part
        if cand.is_file():
            return cand
    return None


def _save_or_clean_log(log_dir: Path, stem: str, status: str, output: str) -> None:
    log_path = log_dir / f"{stem}.log"
    if status == "pass":
        log_path.unlink(missing_ok=True)
    else:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path.write_text(output, encoding="utf-8", errors="replace")


def _tail_lines(text: str, max_lines: int = 8) -> str:
    lines = [ln.rstrip() for ln in (text or "").splitlines() if ln.strip()]
    return "\n".join(lines[-max_lines:])


def _prioritize_paths(*dirs: Path) -> None:
    for d in dirs:
        s = str(d)
        while s in sys.path:
            sys.path.remove(s)
        sys.path.insert(0, s)


def _skip_excel_requested() -> bool:
    return os.environ.get("ROBO2_SKIP_EXCEL", "").strip().lower() in ("1", "true", "yes", "on")


def _normalize_env_base_url() -> str:
    """Normalize BASE_URL in os.environ (or drop blank overrides so .env fallback works)."""
    raw = os.environ.get("BASE_URL")
    if raw is None:
        return ""
    if not raw.strip():
        os.environ.pop("BASE_URL", None)
        return ""
    try:
        from env_config import normalize_base_url

        normalized = normalize_base_url(raw)
    except Exception:
        cleaned = raw.strip()
        if "://" not in cleaned:
            cleaned = "https://" + cleaned
        normalized = cleaned.rstrip("/")
    if normalized:
        os.environ["BASE_URL"] = normalized
    else:
        os.environ.pop("BASE_URL", None)
    return normalized


def _resolve_worker_download_dir(default_dir: Path) -> tuple[Path, bool]:
    """Return `(download_dir, cleanup_after)` supporting shared Docker VNC volumes cleanly."""
    remote_url = os.environ.get("SELENIUM_REMOTE_URL", "").strip()
    shared_dl = os.environ.get("SELENIUM_SHARED_DOWNLOADS", "").strip()
    if remote_url and shared_dl:
        dl = Path(shared_dl)
        dl.mkdir(parents=True, exist_ok=True)
        return dl, False
    dl = default_dir.resolve()
    dl.mkdir(parents=True, exist_ok=True)
    return dl, True


# =============================================================================
# 1. DMS Module Batch Executor (Persistent Chrome + Parallel Chunks + Batch Excel)
# =============================================================================

def _run_dms_serial_chunk(
    pairs: list[tuple[str, Path]],
    headless: bool,
    log_dir: Path,
    worker_id: int = 0,
    app_dir: Path | None = None,
):
    os.environ["DMS_HEADLESS"] = "true" if headless else "false"
    os.environ["HEADLESS"] = "true" if headless else "false"
    dl_dir: Path | None = None
    cleanup_dl = False
    base_dl_root = (app_dir / "downloads") if app_dir is not None else Path("downloads")
    if worker_id > 0:
        dl_dir, cleanup_dl = _resolve_worker_download_dir(base_dl_root / f"gui_dms_w{worker_id}")
        os.environ["DOWNLOAD_DIR"] = str(dl_dir)
    elif os.environ.get("SELENIUM_REMOTE_URL", "").strip() and os.environ.get("SELENIUM_SHARED_DOWNLOADS", "").strip():
        dl_dir, cleanup_dl = _resolve_worker_download_dir(base_dl_root / "gui_dms_shared")
        os.environ["DOWNLOAD_DIR"] = str(dl_dir)

    import common as c
    sys.modules["common"] = c
    import run_all as dms_runner

    driver = None
    session = None
    outcomes = []

    def _ensure():
        nonlocal driver, session
        if session is not None and session.is_driver_alive():
            return session
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass
        driver, wait = c.start_browser()
        session = c.DmsSession(driver, wait, c.create_allure_reporter())
        return session

    try:
        for rel_script, path in pairs:
            emit_event({"type": "start", "script": rel_script})
            buf = io.StringIO()
            t0 = time.monotonic()
            outcome = None
            try:
                active_session = _ensure()
                ctx = c.RunnerContext(
                    shared_session=active_session,
                    defer_excel=True,
                    raise_exit=False,
                )
                c.set_runner_context(ctx)
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                    mod = dms_runner._load_test_module(path)
                    if hasattr(mod, "main") and callable(mod.main):
                        mod.main()
                    else:
                        raise RuntimeError(f"{path.name} has no callable main()")
                outcome = ctx.last_outcome
            except Exception as exc:
                buf.write("\n" + traceback.format_exc())
                outcome = c.TestOutcome(
                    test_case_id=dms_runner.extract_test_case_id(path) or path.stem,
                    status="broken",
                    excel_status="Fail",
                    actual=f"Runner Error - {type(exc).__name__}: {exc}",
                    seconds=time.monotonic() - t0,
                    driver_broken=True,
                )
            finally:
                c.set_runner_context(None)

            elapsed = time.monotonic() - t0
            if outcome is None:
                outcome = c.TestOutcome(
                    test_case_id=dms_runner.extract_test_case_id(path) or path.stem,
                    status="broken",
                    excel_status="Fail",
                    actual="Test exited without calling run_dms_test()",
                    seconds=elapsed,
                )

            if outcome.driver_broken:
                try:
                    if driver is not None:
                        driver.quit()
                except Exception:
                    pass
                driver = None
                session = None

            gui_status = _status_from_outcome(outcome.status)
            _save_or_clean_log(log_dir, path.stem, gui_status, buf.getvalue())
            outcomes.append(outcome)
            emit_event(
                {
                    "type": "done",
                    "script": rel_script,
                    "status": gui_status,
                    "duration": round(elapsed, 2),
                    "actual": (outcome.actual or "")[:240],
                    "log_tail": "" if gui_status == "pass" else _tail_lines(buf.getvalue(), 6),
                }
            )
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass
        if cleanup_dl and dl_dir is not None:
            shutil.rmtree(dl_dir, ignore_errors=True)
    return outcomes


def run_dms_chunk_entrypoint(
    worker_id: int,
    headless: bool,
    out_json_path: Path,
    rel_scripts: list[str],
    app_dir: Path,
    bundle_dir: Path,
) -> int:
    """Child process entrypoint for parallel DMS chunks (frozen-safe, isolated DOWNLOAD_DIR)."""
    _prioritize_paths(bundle_dir, app_dir)
    _normalize_env_base_url()
    pairs = []
    for rel in rel_scripts:
        p = _resolve_script(rel, app_dir, bundle_dir)
        if p is not None:
            pairs.append((rel, p))
    outcomes = _run_dms_serial_chunk(
        pairs,
        headless=headless,
        log_dir=app_dir / "logs",
        worker_id=worker_id,
        app_dir=app_dir,
    )
    serialized = [
        {
            "test_case_id": o.test_case_id,
            "status": o.status,
            "excel_status": o.excel_status,
            "actual": o.actual,
            "shot_paths": list(o.shot_paths),
            "row_entries": [list(x) for x in o.row_entries],
            "multi_row": bool(o.multi_row),
            "seconds": float(o.seconds),
        }
        for o in outcomes
    ]
    out_json_path.write_text(json.dumps(serialized, ensure_ascii=False), encoding="utf-8")
    return 0


def _run_dms_batch(
    pairs: list[tuple[str, Path]],
    workers: int,
    headless: bool,
    app_dir: Path,
    bundle_dir: Path,
    gui_entry_script: Path,
) -> int:
    _prioritize_paths(bundle_dir, app_dir)
    os.environ["DMS_HEADLESS"] = "true" if headless else "false"
    os.environ["HEADLESS"] = "true" if headless else "false"

    import common as c
    sys.modules["common"] = c
    import run_all as dms_runner

    tc_ids = [tid for tid in (dms_runner.extract_test_case_id(p) for _, p in pairs) if tid]
    skip_excel = _skip_excel_requested()
    if not skip_excel:
        c.validate_excel_writable(tc_ids)

    all_outcomes: list[c.TestOutcome] = []
    log_dir = app_dir / "logs"

    if workers <= 1 or len(pairs) <= 1:
        emit_event(
            {
                "type": "info",
                "message": f"[DMS] Persistent-browser mode (1 Chrome, {len(pairs)} test(s), headless={headless})",
            }
        )
        all_outcomes.extend(_run_dms_serial_chunk(pairs, headless=headless, log_dir=log_dir))
    else:
        par_pairs = [(r, p) for r, p in pairs if not dms_runner.is_serial_only(p)]
        ser_pairs = [(r, p) for r, p in pairs if dms_runner.is_serial_only(p)]
        n_workers = min(workers, len(par_pairs)) if par_pairs else 0
        emit_event(
            {
                "type": "info",
                "message": (
                    f"[DMS] Persistent pool: {len(par_pairs)} parallel test(s) on {n_workers} worker(s) "
                    f"+ {len(ser_pairs)} serial test(s) (headless={headless})"
                ),
            }
        )

        if par_pairs:
            buckets: list[list[tuple[str, Path]]] = [[] for _ in range(n_workers)]
            for idx, item in enumerate(par_pairs):
                buckets[idx % n_workers].append(item)

            with tempfile.TemporaryDirectory(prefix="dms_gui_chunks_") as td:
                procs: list[tuple[subprocess.Popen, Path]] = []
                no_win = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
                for wid, bucket in enumerate(buckets, start=1):
                    out_file = Path(td) / f"chunk_{wid}.json"
                    if getattr(sys, "frozen", False):
                        cmd = [
                            sys.executable,
                            "--worker-dms-chunk",
                            str(wid),
                            "1" if headless else "0",
                            str(out_file),
                            *[r for r, _ in bucket],
                        ]
                    else:
                        cmd = [
                            sys.executable,
                            str(gui_entry_script),
                            "--worker-dms-chunk",
                            str(wid),
                            "1" if headless else "0",
                            str(out_file),
                            *[r for r, _ in bucket],
                        ]
                    proc = subprocess.Popen(
                        cmd,
                        cwd=str(app_dir),
                        env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        bufsize=1,
                        creationflags=no_win,
                    )
                    procs.append((proc, out_file))
                    if wid < n_workers:
                        time.sleep(0.35)

                def _pump(p: subprocess.Popen) -> None:
                    if p.stdout is None:
                        return
                    for line in p.stdout:
                        if line.startswith(EVENT_PREFIX):
                            with _EMIT_LOCK:
                                _REAL_STDOUT.write(line)
                                _REAL_STDOUT.flush()

                pump_threads = [threading.Thread(target=_pump, args=(p,), daemon=True) for p, _ in procs]
                for t in pump_threads:
                    t.start()
                for p, _ in procs:
                    p.wait()
                for t in pump_threads:
                    t.join(timeout=5)

                for _p, out_file in procs:
                    if out_file.is_file():
                        rows = json.loads(out_file.read_text(encoding="utf-8"))
                        for item in rows:
                            all_outcomes.append(
                                c.TestOutcome(
                                    test_case_id=item["test_case_id"],
                                    status=item["status"],
                                    excel_status=item["excel_status"],
                                    actual=item["actual"],
                                    shot_paths=item.get("shot_paths", []),
                                    row_entries=[tuple(x) for x in item.get("row_entries", [])],
                                    multi_row=bool(item.get("multi_row")),
                                    seconds=float(item.get("seconds", 0.0)),
                                )
                            )

        if ser_pairs:
            all_outcomes.extend(_run_dms_serial_chunk(ser_pairs, headless=headless, log_dir=log_dir))

    if all_outcomes and not skip_excel:
        c.write_results_batch(all_outcomes)
        emit_event({"type": "excel_saved", "module": "DMS", "count": len(all_outcomes)})

    return 1 if any(o.status in ("failed", "broken") for o in all_outcomes) else 0


# =============================================================================
# 2. Report Module Batch Executor (Role-Grouped + Persistent Workers + Batch Excel)
# =============================================================================

def _run_report_batch(
    pairs: list[tuple[str, Path]],
    workers: int,
    headless: bool,
    app_dir: Path,
    bundle_dir: Path,
) -> int:
    rep_dir = app_dir / "report" if (app_dir / "report").is_dir() else (bundle_dir / "report")
    _prioritize_paths(bundle_dir, app_dir, rep_dir)
    os.environ["REPORT_HEADLESS"] = "1" if headless else "0"
    os.environ["HEADLESS"] = "1" if headless else "0"

    c = importlib.import_module("report.common")
    sys.modules["common"] = c
    sys.modules["report.common"] = c
    rep_runner = importlib.import_module("report.run_all")

    path_to_rel = {p.resolve(): rel for rel, p in pairs}
    files = [p for _, p in pairs]
    tc_ids = [rep_runner.inspect_script_metadata(f)[0] for f in files]
    skip_excel = _skip_excel_requested()
    if not skip_excel:
        c.validate_excel_test_ids(tc_ids)

    ordered_files = rep_runner.order_by_user_session(files)
    n_workers = max(1, min(workers, len(ordered_files)))
    emit_event(
        {
            "type": "info",
            "message": (
                f"[Report] Persistent role-grouped mode ({len(ordered_files)} test(s), "
                f"workers={n_workers}, headless={headless})"
            ),
        }
    )

    chunks = rep_runner.partition_round_robin(list(enumerate(ordered_files, start=1)), n_workers)
    all_outcomes: list[c.TestOutcome] = []
    out_lock = threading.Lock()
    log_dir = rep_dir / "logs"

    sys.stdout = _ThreadStdoutRouter(_REAL_STDOUT)
    try:
        def _worker(wid: int, batch: list[tuple[int, Path]]) -> None:
            if wid > 1:
                time.sleep(0.35 * (wid - 1))
            dl_dir, cleanup_dl = _resolve_worker_download_dir(
                Path(c.DOWNLOAD_DIR).resolve() / f"gui_rep_w{wid}"
            )
            session = None

            def _ensure():
                nonlocal session
                if session is not None and session.is_driver_alive():
                    return session
                if session is not None:
                    try:
                        session.driver.quit()
                    except Exception:
                        pass
                drv, wt = c.start_browser(download_dir=dl_dir)
                session = c.ReportSession(drv, wt, c.create_allure_reporter(), download_dir=dl_dir)
                return session

            try:
                for _seq, file in batch:
                    rel_script = path_to_rel.get(file.resolve(), f"report/{file.name}")
                    emit_event({"type": "start", "script": rel_script})
                    buf = io.StringIO()
                    _THREAD_BUF.buf = buf
                    t0 = time.monotonic()
                    outcome = None
                    try:
                        active_session = _ensure()
                        ctx = c.RunnerContext(
                            shared_session=active_session,
                            defer_excel=True,
                            skip_excel_check=True,
                            raise_exit=False,
                        )
                        c.set_runner_context(ctx)
                        runpy.run_path(str(file), run_name="__main__")
                        outcome = ctx.last_outcome
                    except BaseException as exc:
                        buf.write(f"\nUnhandled runner error: {exc}\n{traceback.format_exc()}\n")
                    finally:
                        c.set_runner_context(None)
                        _THREAD_BUF.buf = None

                    elapsed = time.monotonic() - t0
                    if outcome is None:
                        tc_id = rep_runner.inspect_script_metadata(file)[0]
                        outcome = c.TestOutcome(
                            test_case_id=tc_id,
                            status="broken",
                            excel_status="Fail",
                            actual="Test exited without reporting outcome.",
                        )
                    gui_status = _status_from_outcome(outcome.status)
                    _save_or_clean_log(log_dir, file.stem, gui_status, buf.getvalue())
                    with out_lock:
                        all_outcomes.append(outcome)
                    emit_event(
                        {
                            "type": "done",
                            "script": rel_script,
                            "status": gui_status,
                            "duration": round(elapsed, 2),
                            "actual": (outcome.actual or "")[:240],
                            "log_tail": "" if gui_status == "pass" else _tail_lines(buf.getvalue(), 6),
                        }
                    )
            finally:
                if session is not None:
                    try:
                        session.driver.quit()
                    except Exception:
                        pass
                if cleanup_dl:
                    shutil.rmtree(dl_dir, ignore_errors=True)

        if n_workers == 1:
            _worker(1, chunks[0])
        else:
            with ThreadPoolExecutor(max_workers=n_workers) as pool:
                futs = [pool.submit(_worker, i, chunk) for i, chunk in enumerate(chunks, start=1)]
                for f in futs:
                    f.result()
    finally:
        sys.stdout = _REAL_STDOUT

    if all_outcomes and not skip_excel:
        c.write_results_batch(all_outcomes)
        emit_event({"type": "excel_saved", "module": "Report", "count": len(all_outcomes)})

    return 1 if any(o.status in ("failed", "broken") for o in all_outcomes) else 0


# =============================================================================
# 3. Configurable Module Batch Executor (Persistent Chrome + Isolated SSO + Batch Excel)
# =============================================================================

def _run_configurable_batch(
    pairs: list[tuple[str, Path]],
    headless: bool,
    app_dir: Path,
    bundle_dir: Path,
) -> int:
    con_dir = app_dir / "configurable" if (app_dir / "configurable").is_dir() else (bundle_dir / "configurable")
    _prioritize_paths(bundle_dir, app_dir, con_dir)
    os.environ["CONFIGURABLE_HEADLESS"] = "1" if headless else "0"
    os.environ["HEADLESS"] = "1" if headless else "0"

    c = importlib.import_module("configurable.common")
    cfg = importlib.import_module("configurable.configurable_config")
    sys.modules["common"] = c
    sys.modules["configurable.common"] = c
    sys.modules["configurable_config"] = cfg
    con_runner = importlib.import_module("configurable.run_all")

    tc_ids = [con_runner.extract_test_case_id(p) for _, p in pairs]
    skip_excel = _skip_excel_requested()
    if not skip_excel:
        c.validate_excel_test_ids(tc_ids)

    emit_event(
        {
            "type": "info",
            "message": f"[Configurable] Persistent-session mode ({len(pairs)} test(s), headless={headless})",
        }
    )

    dl_dir, cleanup_dl = _resolve_worker_download_dir(
        Path(cfg.DOWNLOAD_DIR).resolve() / "gui_configurable_run"
    )
    os.environ["CONFIGURABLE_WORKER_DOWNLOAD_DIR"] = str(dl_dir)

    session = None
    outcomes: list[c.TestOutcome] = []
    log_dir = con_dir / "logs"

    def _ensure():
        nonlocal session
        if session is not None and session.is_driver_alive():
            return session
        if session is not None:
            try:
                session.driver.quit()
            except Exception:
                pass
        drv, wt = c.start_browser(use_sso_profile=False, download_dir=dl_dir)
        dummy_allure = c.AllureStandaloneWriter("INIT", "init", "")
        session = c.ConfigurableSession(drv, wt, dummy_allure, download_dir=dl_dir)
        return session

    try:
        for rel_script, file in pairs:
            emit_event({"type": "start", "script": rel_script})
            buf = io.StringIO()
            t0 = time.monotonic()
            outcome = None
            try:
                if con_runner.is_sso_script(file):
                    active_session = None
                else:
                    active_session = _ensure()
                ctx = c.RunnerContext(
                    shared_session=active_session,
                    defer_excel=True,
                    raise_exit=False,
                )
                c.set_runner_context(ctx)
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                    runpy.run_path(str(file), run_name="__main__")
                outcome = ctx.last_outcome
            except BaseException as exc:
                buf.write(f"\nUnhandled runner error: {exc}\n{traceback.format_exc()}\n")
            finally:
                c.set_runner_context(None)

            elapsed = time.monotonic() - t0
            if outcome is None:
                outcome = c.TestOutcome(
                    test_case_id=con_runner.extract_test_case_id(file),
                    status="broken",
                    excel_status="Fail",
                    actual="Test exited without reporting outcome.",
                )
            gui_status = _status_from_outcome(outcome.status)
            _save_or_clean_log(log_dir, file.stem, gui_status, buf.getvalue())
            outcomes.append(outcome)
            emit_event(
                {
                    "type": "done",
                    "script": rel_script,
                    "status": gui_status,
                    "duration": round(elapsed, 2),
                    "actual": (outcome.actual or "")[:240],
                    "log_tail": "" if gui_status == "pass" else _tail_lines(buf.getvalue(), 6),
                }
            )
    finally:
        if session is not None:
            try:
                session.driver.quit()
            except Exception:
                pass
        if cleanup_dl:
            shutil.rmtree(dl_dir, ignore_errors=True)
        os.environ.pop("CONFIGURABLE_WORKER_DOWNLOAD_DIR", None)

    if outcomes and not skip_excel:
        c.write_results_batch(outcomes)
        emit_event({"type": "excel_saved", "module": "Configurable", "count": len(outcomes)})

    return 1 if any(o.status in ("failed", "broken") for o in outcomes) else 0


# =============================================================================
# 4. Workflow Module Batch Executor (Persistent Pool + CDP Cookies + Batch Excel)
# =============================================================================

def _run_workflow_batch(
    pairs: list[tuple[str, Path]],
    workers: int,
    headless: bool,
    app_dir: Path,
    bundle_dir: Path,
) -> int:
    wf_dir = app_dir / "workflow" if (app_dir / "workflow").is_dir() else (bundle_dir / "workflow")
    _prioritize_paths(bundle_dir, app_dir, wf_dir)
    os.environ["WORKFLOW_HEADLESS"] = "true" if headless else "false"
    os.environ["HEADLESS"] = "true" if headless else "false"
    if workers > 1:
        try:
            cur_mail = int(os.getenv("WORKFLOW_EMAIL_TIMEOUT") or "0")
        except ValueError:
            cur_mail = 0
        if cur_mail < 120:
            os.environ["WORKFLOW_EMAIL_TIMEOUT"] = "120"

    c = importlib.import_module("workflow.common")
    sys.modules["common"] = c
    sys.modules["workflow.common"] = c
    wf_runner = importlib.import_module("workflow.run_all")
    sanity_bridge = importlib.import_module("workflow.sanity_bridge")

    sanity_pairs = [(r, p) for r, p in pairs if sanity_bridge.is_sanity_ref(r)]
    wf_pairs = [(r, p) for r, p in pairs if not sanity_bridge.is_sanity_ref(r)]

    sanity_tc_map = {
        item.rel_id: item.tc_id
        for item in sanity_bridge.discover_sanity_tests(app_dir=app_dir, bundle_dir=bundle_dir)
    }
    tc_ids = [sanity_tc_map.get(r, r) for r, _ in sanity_pairs] + [
        wf_runner.extract_test_case_id(p) for _, p in wf_pairs
    ]
    skip_excel = _skip_excel_requested()
    if not skip_excel:
        c.validate_excel_test_ids(tc_ids)

    all_outcomes: list[c.TestOutcome] = []
    out_lock = threading.Lock()
    sessions_to_close: list[c.WorkflowSession] = []
    sessions_lock = threading.Lock()
    log_dir = wf_dir / "logs"

    # Phase A: Run SanityTestingWorkflow tests (WF-TC002..WF-TC184) in one isolated pytest session
    if sanity_pairs:
        def _forward_sanity_evt(evt: dict) -> None:
            etype = evt.get("type")
            if etype == "info":
                emit_event({"type": "info", "message": str(evt.get("message", ""))})
            elif etype == "start":
                emit_event({"type": "start", "script": str(evt.get("script", ""))})
            elif etype == "done":
                emit_event(
                    {
                        "type": "done",
                        "script": str(evt.get("script", "")),
                        "status": str(evt.get("status", "fail")),
                        "duration": float(evt.get("duration") or 0.0),
                        "actual": str(evt.get("actual") or "")[:240],
                        "log_tail": str(evt.get("log_tail") or ""),
                    }
                )

        sanity_res = sanity_bridge.run_sanity_batch(
            [r for r, _ in sanity_pairs],
            headless=headless,
            allure_dir=c.ALLURE_RESULTS_DIR,
            excel_fallback=os.environ.get("EXCEL_PATH", ""),
            app_dir=app_dir,
            bundle_dir=bundle_dir,
            log_dir=log_dir,
            on_event=_forward_sanity_evt,
        )
        all_outcomes.extend(sanity_bridge.to_workflow_outcomes(sanity_res.results))

    # Phase B: Run Workflow runtime scripts (WF-TC185..WF-TC247)
    def _run_one(rel_script: str, file: Path, sess, dl_dir: Path):
        emit_event({"type": "start", "script": rel_script})
        buf = io.StringIO()
        _THREAD_BUF.buf = buf
        t0 = time.monotonic()
        outcome = None
        try:
            if sess is not None and not sess.is_driver_alive():
                try:
                    sess.driver.quit()
                except Exception:
                    pass
                sess = None
            if sess is None:
                drv, wt = c.start_browser(download_dir=dl_dir)
                sess = c.WorkflowSession(drv, wt, c.create_allure_reporter(), download_dir=dl_dir)

            ctx = c.RunnerContext(
                session=sess,
                skip_excel_check=True,
                defer_excel_write=True,
                raise_on_exit=False,
                download_dir=dl_dir,
            )
            c.set_runner_context(ctx)
            try:
                kwargs = wf_runner._load_script_entry(file)
                outcome = c.run_workflow_test(**kwargs)
            finally:
                c.set_runner_context(None)
        except Exception as exc:
            buf.write(f"\n[Runner Error] {file.name}: {exc}\n{traceback.format_exc()}\n")
            outcome = c.TestOutcome(
                test_case_id=wf_runner.extract_test_case_id(file),
                status="broken",
                excel_status="Fail",
                actual=f"Runner error - {type(exc).__name__}: {exc}",
                duration_s=time.monotonic() - t0,
            )
        finally:
            _THREAD_BUF.buf = None

        elapsed = time.monotonic() - t0
        gui_status = _status_from_outcome(outcome.status)
        _save_or_clean_log(log_dir, file.stem, gui_status, buf.getvalue())
        with out_lock:
            all_outcomes.append(outcome)
        emit_event(
            {
                "type": "done",
                "script": rel_script,
                "status": gui_status,
                "duration": round(elapsed, 2),
                "actual": (outcome.actual or "")[:240],
                "log_tail": "" if gui_status == "pass" else _tail_lines(buf.getvalue(), 6),
            }
        )
        return sess

    if wf_pairs:
        sys.stdout = _ThreadStdoutRouter(_REAL_STDOUT)
        try:
            if workers <= 1 or len(wf_pairs) <= 1:
                emit_event(
                    {
                        "type": "info",
                        "message": f"[Workflow] Persistent-browser mode (1 Chrome + CDP cache, {len(wf_pairs)} test(s), headless={headless})",
                    }
                )
                sess = None
                dl_dir, _ = _resolve_worker_download_dir(c.cfg.active_download_dir("gui_w1"))
                for rel_script, file in wf_pairs:
                    sess = _run_one(rel_script, file, sess, dl_dir)
                if sess is not None:
                    sessions_to_close.append(sess)
            else:
                par_pairs = [(r, p) for r, p in wf_pairs if not wf_runner.is_serial_test(p)]
                ser_pairs = [(r, p) for r, p in wf_pairs if wf_runner.is_serial_test(p)]
                n_workers = min(workers, len(par_pairs)) if par_pairs else 0
                emit_event(
                    {
                        "type": "info",
                        "message": (
                            f"[Workflow] Persistent pool: {len(par_pairs)} parallel test(s) on {n_workers} worker(s) "
                            f"+ {len(ser_pairs)} serial test(s) (headless={headless})"
                        ),
                    }
                )
                reusable_serial_sess = None
                if par_pairs:
                    work_q: queue.Queue[tuple[str, Path]] = queue.Queue()
                    for item in par_pairs:
                        work_q.put(item)

                    def _worker_loop(wid: int) -> None:
                        nonlocal reusable_serial_sess
                        if wid > 1:
                            time.sleep(0.35 * (wid - 1))
                        sess = None
                        dl_dir, _ = _resolve_worker_download_dir(c.cfg.active_download_dir(f"gui_w{wid}"))
                        while True:
                            try:
                                rel_s, fpath = work_q.get_nowait()
                            except queue.Empty:
                                break
                            sess = _run_one(rel_s, fpath, sess, dl_dir)
                            work_q.task_done()
                        if sess is not None:
                            with sessions_lock:
                                if ser_pairs and reusable_serial_sess is None:
                                    reusable_serial_sess = sess
                                else:
                                    sessions_to_close.append(sess)

                    with ThreadPoolExecutor(max_workers=n_workers) as pool:
                        futs = [pool.submit(_worker_loop, wid) for wid in range(1, n_workers + 1)]
                        for f in futs:
                            f.result()

                    with sessions_lock:
                        while sessions_to_close:
                            s = sessions_to_close.pop()
                            try:
                                s.driver.quit()
                            except Exception:
                                pass

                if ser_pairs:
                    sess = reusable_serial_sess
                    dl_dir, _ = _resolve_worker_download_dir(c.cfg.active_download_dir("gui_serial"))
                    for rel_script, file in ser_pairs:
                        sess = _run_one(rel_script, file, sess, dl_dir)
                    if sess is not None:
                        sessions_to_close.append(sess)
        finally:
            sys.stdout = _REAL_STDOUT
            for s in sessions_to_close:
                try:
                    s.driver.quit()
                except Exception:
                    pass

    if all_outcomes and not skip_excel:
        c.write_results_batch(all_outcomes)
        emit_event({"type": "excel_saved", "module": "Workflow", "count": len(all_outcomes)})

    return 1 if any(o.status in ("failed", "broken") for o in all_outcomes) else 0


# =============================================================================
# 4B. Core Module Batch Executor (Persistent Chrome + Single Login, Zero Edits to core/)
# =============================================================================

_CORE_EXCLUDED_FILES = {"config.py", "helpers.py", "main.py", "__init__.py"}


def _run_core_batch(
    pairs: list[tuple[str, Path]],
    headless: bool,
    app_dir: Path,
    bundle_dir: Path,
) -> int:
    core_dir = app_dir / "core" if (app_dir / "core").is_dir() else (bundle_dir / "core")
    if not core_dir.is_dir():
        emit_event({"type": "info", "message": f"[Core] Directory not found: {core_dir}"})
        return 1

    prev_cwd = os.getcwd()
    prev_sys_path = list(sys.path)
    log_dir = core_dir / "logs"

    # Optional Allure 2 reporting into the active job's allure-results dir
    allure_reporter_cls = None
    allure_dir = None
    try:
        ar_mod = importlib.import_module("allure_reporter")
        allure_reporter_cls = getattr(ar_mod, "AllureReporter", None)
        raw_allure = os.environ.get("ALLURE_RESULTS_DIR", "").strip()
        allure_dir = Path(raw_allure) if raw_allure else (app_dir / "allure-results")
    except Exception:
        allure_reporter_cls = None

    # Clear colliding module names so core's own config/helpers/authentication resolve cleanly
    for mod_name in ("config", "helpers", "authentication"):
        sys.modules.pop(mod_name, None)

    _prioritize_paths(core_dir)
    os.chdir(str(core_dir))

    # Load core/.env (filling in any core-specific keys not already in os.environ)
    try:
        from dotenv import load_dotenv

        core_env = core_dir / ".env"
        if core_env.is_file():
            load_dotenv(core_env, override=False)
    except Exception:
        pass

    # Safe fallbacks for containerized runs where core/.env is not present
    _normalize_env_base_url()
    if not os.environ.get("APP_USERNAME") and os.environ.get("ADMIN_USERNAME"):
        os.environ["APP_USERNAME"] = os.environ["ADMIN_USERNAME"]
    if not os.environ.get("APP_PASSWORD") and os.environ.get("ADMIN_PASSWORD"):
        os.environ["APP_PASSWORD"] = os.environ["ADMIN_PASSWORD"]
    os.environ.setdefault("AUTHENTICATION", "/")

    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.support.ui import WebDriverWait

    core_cfg = importlib.import_module("config")
    core_auth = importlib.import_module("authentication")

    emit_event(
        {
            "type": "info",
            "message": f"[Core] Persistent-browser mode (1 Chrome, {len(pairs)} module(s), headless={headless})",
        }
    )

    driver = None
    wait = None
    any_failed = False

    def _start_core_driver():
        opts = Options()
        if headless and not os.environ.get("SELENIUM_REMOTE_URL", "").strip():
            opts.add_argument("--headless=new")
            opts.add_argument("--window-size=1920,1080")
        opts.add_argument("--disable-notifications")
        drv = webdriver.Chrome(options=opts)
        try:
            if not headless:
                drv.maximize_window()
        except Exception:
            pass
        wt = WebDriverWait(drv, timeout=10)
        return drv, wt

    def _ensure_driver():
        nonlocal driver, wait
        if driver is not None:
            try:
                _ = driver.window_handles
                return driver, wait
            except Exception:
                try:
                    driver.quit()
                except Exception:
                    pass
                driver = None
                wait = None
        driver, wait = _start_core_driver()
        driver.get(core_cfg.url("AUTHENTICATION"))
        if not core_auth.is_logged_in(driver=driver, wait=wait, username=core_cfg.USERNAME):
            core_auth.login(
                driver=driver,
                wait=wait,
                username=core_cfg.USERNAME,
                password=core_cfg.PASSWORD,
            )
        return driver, wait

    try:
        for rel_script, file in pairs:
            emit_event({"type": "start", "script": rel_script})
            buf = io.StringIO()
            t0 = time.monotonic()
            gui_status = "fail"
            actual = ""

            try:
                drv, wt = _ensure_driver()
                mod_name = file.stem
                sys.modules.pop(mod_name, None)
                spec = importlib.util.spec_from_file_location(mod_name, str(file))
                if spec is None or spec.loader is None:
                    raise ImportError(f"Could not load spec for {file}")
                mod = importlib.util.module_from_spec(spec)
                sys.modules[mod_name] = mod
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                    spec.loader.exec_module(mod)
                    if not hasattr(mod, "run_tests") or not callable(mod.run_tests):
                        raise RuntimeError(f"{file.name} has no callable run_tests(driver, wait)")
                    res = mod.run_tests(drv, wt)
                if isinstance(res, (list, tuple)):
                    passed_cnt = sum(1 for r in res if bool(r))
                    total_cnt = len(res)
                    gui_status = "pass" if (total_cnt > 0 and passed_cnt == total_cnt) else "fail"
                    actual = f"{passed_cnt}/{total_cnt} core check(s) passed"
                else:
                    gui_status = "pass" if bool(res) else "fail"
                    actual = "Passed" if gui_status == "pass" else "Failed"
            except Exception as exc:
                buf.write(f"\n[Core Runner Error] {file.name}: {exc}\n{traceback.format_exc()}\n")
                gui_status = "fail"
                actual = f"{type(exc).__name__}: {exc}"
                try:
                    if driver is not None:
                        driver.quit()
                except Exception:
                    pass
                driver = None
                wait = None

            elapsed = time.monotonic() - t0
            output_txt = buf.getvalue()
            if gui_status != "pass":
                any_failed = True
            _save_or_clean_log(log_dir, file.stem, gui_status, output_txt)

            # Write Allure 2 result for Web Runner / Allure viewer parity
            if allure_reporter_cls is not None and allure_dir is not None:
                try:
                    rep = allure_reporter_cls(allure_dir)
                    rep.start_test(
                        test_case_id=f"CORE-{file.stem.upper()}",
                        title=f"Core - {file.stem.replace('_', ' ').title()}",
                        suite="Core",
                        feature="Core",
                    )
                    if output_txt.strip():
                        rep.attach_text("Console Output", output_txt)
                    rep.finish_test(
                        status="passed" if gui_status == "pass" else "failed",
                        message=actual,
                    )
                except Exception:
                    pass

            emit_event(
                {
                    "type": "done",
                    "script": rel_script,
                    "status": gui_status,
                    "duration": round(elapsed, 2),
                    "actual": actual[:240],
                    "log_tail": "" if gui_status == "pass" else _tail_lines(output_txt, 8),
                }
            )
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass
        os.chdir(prev_cwd)
        sys.path[:] = prev_sys_path

    return 1 if any_failed else 0


# =============================================================================
# 5. Unified Dispatcher called by `app_gui.py --worker-module ...`
# =============================================================================

def run_module_worker(
    module_name: str,
    sheet_name: str,
    workers: int,
    headless: bool,
    rel_scripts: list[str],
    app_dir: Path,
    bundle_dir: Path,
    gui_entry_script: Path,
) -> int:
    os.environ["SHEET_NAME"] = sheet_name
    _prioritize_paths(bundle_dir, app_dir)
    _normalize_env_base_url()
    pairs: list[tuple[str, Path]] = []
    for rel in rel_scripts:
        p = _resolve_script(rel, app_dir, bundle_dir)
        if p is None:
            emit_event(
                {
                    "type": "done",
                    "script": rel,
                    "status": "fail",
                    "duration": 0.0,
                    "actual": f"Script file '{rel}' not found.",
                    "log_tail": "",
                }
            )
            continue
        pairs.append((rel, p))

    if not pairs:
        return 1

    key = module_name.strip().lower()
    if key == "core":
        return _run_core_batch(pairs, headless, app_dir, bundle_dir)
    if key == "dms":
        return _run_dms_batch(pairs, workers, headless, app_dir, bundle_dir, gui_entry_script)
    if key == "report":
        return _run_report_batch(pairs, workers, headless, app_dir, bundle_dir)
    if key == "configurable":
        return _run_configurable_batch(pairs, headless, app_dir, bundle_dir)
    if key == "workflow":
        return _run_workflow_batch(pairs, workers, headless, app_dir, bundle_dir)
    raise ValueError(f"Unsupported batch module: {module_name}")


def _cli_main(argv: list[str] | None = None) -> int:
    """CLI / Web-backend entrypoint: `python gui_worker.py --worker-module <Module> <Sheet> <Workers> <Headless 0|1> <script1> ...`."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) >= 5 and args[0] == "--worker-module":
        app_dir = Path(__file__).resolve().parent
        bundle_dir = Path(getattr(sys, "_MEIPASS", app_dir))
        module_name = args[1]
        sheet_name = args[2]
        workers = max(1, int(args[3]))
        headless = args[4].strip().lower() in ("1", "true", "yes", "on")
        rel_scripts = args[5:]
        return run_module_worker(
            module_name=module_name,
            sheet_name=sheet_name,
            workers=workers,
            headless=headless,
            rel_scripts=rel_scripts,
            app_dir=app_dir,
            bundle_dir=bundle_dir,
            gui_entry_script=app_dir / "app_gui.py",
        )
    if len(args) >= 4 and args[0] == "--worker-dms-chunk":
        app_dir = Path(__file__).resolve().parent
        bundle_dir = Path(getattr(sys, "_MEIPASS", app_dir))
        worker_id = int(args[1])
        headless = args[2].strip().lower() in ("1", "true", "yes", "on")
        out_json = Path(args[3])
        rel_scripts = args[4:]
        return run_dms_chunk_entrypoint(
            worker_id=worker_id,
            headless=headless,
            out_json_path=out_json,
            rel_scripts=rel_scripts,
            app_dir=app_dir,
            bundle_dir=bundle_dir,
        )
    print(
        "Usage: python gui_worker.py --worker-module <Core|DMS|Report|Configurable|Workflow> "
        "<Sheet> <Workers> <Headless 0|1> <script1> [script2 ...]",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(_cli_main())
