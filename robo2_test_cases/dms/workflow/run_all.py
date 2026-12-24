"""
Fast in-process persistent-browser runner for the unified Workflow test suite.

Covers both:
- SanityTestingWorkflow (WF-TC002 .. WF-TC184, pytest single-session runner)
- Workflow runtime suite (WF-TC185 .. WF-TC247, persistent Chrome + CDP cookie cache)

    python run_all.py                         run ALL workflow tests (WF-TC002..WF-TC247)
    python run_all.py wf002 wf195             run matching tests across both suites
    python run_all.py WF-TC002:WF-TC005       run a SanityTestingWorkflow TC range
    python run_all.py --sanity-only           run only SanityTestingWorkflow (WF-TC002..WF-TC184)
    python run_all.py --skip-sanity           run only wf185..wf247 scripts
    python run_all.py --workers 3 --headless  parallel persistent workers for wf185..wf247 + headless sanity
    python run_all.py --clean-allure          clear stale allure-results before executing
    python run_all.py --no-excel              skip main Excel read/write (fastest for dev loops)
    python run_all.py --fresh-browser         launch a clean Chrome per wf185..wf247 test
    python run_all.py --subprocess            legacy isolated-subprocess mode for wf185..wf247

Output of failed, blocked, or timed-out tests is saved in logs/<test file>.log
and Allure 2 results are written to ../allure-results/ (or WORKFLOW_ALLURE_RESULTS_DIR).
Keep the Excel file closed while this runs (unless using --no-excel).
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import importlib.util
import io
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback

FOLDER = Path(__file__).resolve().parent
PROJECT_ROOT = FOLDER.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(FOLDER) in sys.path:
    sys.path.remove(str(FOLDER))
sys.path.insert(0, str(FOLDER))

LOG_DIR = FOLDER / "logs"
TIMEOUT_SECONDS = 600

# Tests that mutate shared account delegation, unclaimed task assignments, queries, drafts,
# or top Inbox/queue rows must run serially so parallel workers never steal or modify each other's state.
SERIAL_TEST_PREFIXES: tuple[str, ...] = (
    "wf185_",
    "wf186_",
    "wf187_",
    "wf188_",
    "wf189_",
    "wf190_",
    "wf191_",
    "wf192_",
    "wf193_",
    "wf194_",
    "wf196_",
    "wf197_",
    "wf201_",
    "wf202_",
    "wf203_",
    "wf204_",
    "wf205_",
    "wf206_",
    "wf207_",
    "wf214_",
    "wf215_",
    "wf216_",
    "wf217_",
    "wf218_",
    "wf219_",
    "wf220_",
    "wf221_",
    "wf222_",
    "wf226_",
    "wf229_",
    "wf230_",
    "wf231_",
    "wf232_",
    "wf233_",
    "wf234_",
    "wf235_",
    "wf236_",
    "wf243_",
    "wf244_",
    "wf245_",
    "wf246_",
    "wf247_",
)

_PRINT_LOCK = threading.Lock()
_LOAD_LOCK = threading.Lock()
_THREAD_OUTPUT = threading.local()


class _ThreadLocalStdout:
    """Route print() output per worker thread into its own buffer while preserving fallback stdout."""

    def __init__(self, real_stdout):
        self._real = real_stdout

    def write(self, data: str) -> int:
        buf = getattr(_THREAD_OUTPUT, "buf", None)
        if buf is not None:
            return buf.write(data)
        return self._real.write(data)

    def flush(self) -> None:
        buf = getattr(_THREAD_OUTPUT, "buf", None)
        if buf is not None:
            buf.flush()
        else:
            self._real.flush()

    def isatty(self) -> bool:
        return False


def find_tests(filters: list[str]) -> list[Path]:
    """Return sorted wfXXX_*.py test scripts, optionally filtered by filename prefix or WF-TC ID."""
    files = sorted(FOLDER.glob("wf[0-9]*.py"))
    if filters:
        norm_filters: list[str] = []
        for raw in filters:
            low = raw.strip().lower()
            if not low:
                continue
            norm_filters.append(low)
            if low.startswith("wf-tc"):
                norm_filters.append("wf" + low[5:])
        files = [
            f for f in files
            if any(f.name.lower().startswith(text) for text in norm_filters)
        ]
    return files


def _try_import_sanity_bridge():
    """Import `workflow.sanity_bridge` if present; return None cleanly when running standalone wf185..wf247."""
    try:
        from workflow import sanity_bridge
        return sanity_bridge
    except ImportError:
        try:
            import sanity_bridge  # type: ignore[import-not-found]
            return sanity_bridge
        except ImportError:
            return None


def find_sanity_tests(filters: list[str]):
    """Return matching SanityTestingWorkflow tests (WF-TC002..WF-TC184), or [] if unavailable."""
    bridge = _try_import_sanity_bridge()
    if bridge is None:
        return []
    return bridge.filter_sanity_tests(filters)


def extract_test_case_id(file: Path) -> str:
    """Extract TEST_CASE_ID literal from a wfXXX_*.py script without executing it."""
    text = file.read_text(encoding="utf-8", errors="replace")
    match = re.search(r'TEST_CASE_ID\s*=\s*["\'](WF-TC\d+)["\']', text)
    return match.group(1) if match else file.stem.upper()


def is_serial_test(file: Path) -> bool:
    return file.name.startswith(SERIAL_TEST_PREFIXES)


def clean_allure_dir(allure_dir: Path) -> None:
    if allure_dir.is_dir():
        for entry in allure_dir.iterdir():
            try:
                if entry.is_dir():
                    shutil.rmtree(entry, ignore_errors=True)
                else:
                    entry.unlink(missing_ok=True)
            except OSError:
                pass


def _load_script_entry(file: Path):
    """Import a wfXXX_*.py script safely and return (module, test_fn, run_kwargs)."""
    import common as c  # noqa: E402

    mod_name = f"_wf_script_{file.stem}"
    with _LOAD_LOCK:
        sys.modules["common"] = c
        spec = importlib.util.spec_from_file_location(mod_name, str(file))
        if spec is None or spec.loader is None:
            raise ImportError(f"Could not load spec for {file}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

    tc_id = getattr(mod, "TEST_CASE_ID", extract_test_case_id(file))
    route = getattr(mod, "ROUTE", c.cfg.ROUTE_INBOX)
    feature = getattr(mod, "FEATURE", None)

    test_fn = None
    for attr_name in dir(mod):
        if attr_name.startswith("test_") and callable(getattr(mod, attr_name)):
            test_fn = getattr(mod, attr_name)
            break
    if test_fn is None:
        raise LookupError(f"No test_* function found in {file.name}")

    # Parse required_roles / required_process_key / required_env / auto_login_role from script source
    src = file.read_text(encoding="utf-8", errors="replace")
    run_kwargs: dict[str, object] = {
        "test_case_id": tc_id,
        "test_fn": test_fn,
        "route": route,
        "doc": mod.__doc__,
        "feature": feature,
    }
    if "run_workflow_test(" in src:
        # Evaluate only literal keyword args via AST for exact parity with standalone __main__
        import ast

        tree = ast.parse(src, filename=str(file))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "run_workflow_test"
            ):
                for kw in node.keywords:
                    if kw.arg in ("required_env", "required_roles", "required_process_key", "auto_login_role"):
                        try:
                            run_kwargs[kw.arg] = ast.literal_eval(kw.value)
                        except Exception:
                            pass
                break
    return run_kwargs


def _run_in_process_one(
    file: Path,
    worker_session,
    download_dir: Path,
    *,
    fresh_browser: bool,
    no_excel: bool,
) -> tuple[str, float, object | None, object]:
    """Execute one wfXXX_*.py script in-process on `worker_session`. Returns (status, secs, outcome, session)."""
    import common as c

    log_path = LOG_DIR / f"{file.stem}.log"
    buf = io.StringIO()
    _THREAD_OUTPUT.buf = buf
    start = time.monotonic()
    outcome = None

    try:
        if fresh_browser:
            active_session = None
        else:
            if worker_session is not None and not worker_session.is_driver_alive():
                try:
                    worker_session.driver.quit()
                except Exception:
                    pass
                worker_session = None
            if worker_session is None:
                driver, wait = c.start_browser(download_dir=download_dir)
                worker_session = c.WorkflowSession(
                    driver, wait, c.create_allure_reporter(), download_dir=download_dir
                )
            active_session = worker_session

        ctx = c.RunnerContext(
            session=active_session,
            skip_excel_check=True,
            defer_excel_write=True,
            raise_on_exit=False,
            download_dir=download_dir,
        )
        c.set_runner_context(ctx)
        try:
            kwargs = _load_script_entry(file)
            outcome = c.run_workflow_test(**kwargs)
        finally:
            c.set_runner_context(None)

        if outcome.status == "passed":
            status = "PASS"
        elif outcome.status == "skipped":
            status = "BLOCKED"
        else:
            status = "FAIL"
    except Exception as exc:
        status = "FAIL"
        buf.write(f"\n[Runner Error] {file.name}: {exc}\n{traceback.format_exc()}\n")
        outcome = c.TestOutcome(
            test_case_id=extract_test_case_id(file),
            status="broken",
            excel_status="Fail",
            actual=f"Runner error - {type(exc).__name__}: {exc}",
            duration_s=time.monotonic() - start,
        )
    finally:
        _THREAD_OUTPUT.buf = None

    elapsed = time.monotonic() - start
    output = buf.getvalue()
    if status == "PASS":
        log_path.unlink(missing_ok=True)
    else:
        LOG_DIR.mkdir(exist_ok=True)
        log_path.write_text(output, encoding="utf-8")

    return status, elapsed, outcome, worker_session


def run_one_subprocess(file: Path, extra_env: dict[str, str] | None = None) -> tuple[str, float]:
    """Legacy isolated-subprocess execution for one test file."""
    log_path = LOG_DIR / f"{file.stem}.log"
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    if extra_env:
        env.update(extra_env)
    start = time.monotonic()
    output = ""
    no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        result = subprocess.run(
            [sys.executable, file.name],
            cwd=FOLDER,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_SECONDS,
            creationflags=no_win,
        )
        output = result.stdout or ""
        if result.returncode == 0:
            status = "PASS"
        elif result.returncode == 2:
            status = "BLOCKED"
        else:
            status = "FAIL"
    except subprocess.TimeoutExpired as exc:
        status = "TIMEOUT"
        output = exc.output.decode("utf-8", errors="replace") if isinstance(exc.output, bytes) else (exc.output or "")

    if status == "PASS":
        log_path.unlink(missing_ok=True)
    else:
        LOG_DIR.mkdir(exist_ok=True)
        log_path.write_text(output, encoding="utf-8")

    return status, time.monotonic() - start


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Robo2mation Workflow Selenium tests.")
    parser.add_argument(
        "filters",
        nargs="*",
        help="Optional prefixes, TC IDs, or ranges (e.g., wf002 WF-TC002:WF-TC005 wf193 wf197).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Persistent parallel browser workers for independent wf185..wf247 tests (default: 1).",
    )
    parser.add_argument("--headless", action="store_true", help="Run Chrome in headless mode.")
    parser.add_argument("--clean-allure", action="store_true", help="Clear allure-results before run.")
    parser.add_argument("--no-excel", action="store_true", help="Skip main Excel validation & saving.")
    parser.add_argument(
        "--sanity-only",
        action="store_true",
        help="Run only SanityTestingWorkflow tests (WF-TC002..WF-TC184).",
    )
    parser.add_argument(
        "--skip-sanity",
        action="store_true",
        help="Skip SanityTestingWorkflow tests and run only wf185..wf247 scripts.",
    )
    parser.add_argument(
        "--fresh-browser",
        action="store_true",
        help="Launch a new Chrome window per wf185..wf247 test (still in-process with batched Excel).",
    )
    parser.add_argument(
        "--subprocess",
        action="store_true",
        help="Run each wf185..wf247 test in its own isolated Python subprocess (legacy mode).",
    )
    parser.add_argument(
        "--base-url",
        default="",
        help="Override target application BASE_URL (e.g. https://customer.robo2mation.com).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    if args.base_url:
        from env_config import validate_base_url

        ok, val = validate_base_url(args.base_url)
        if not ok:
            print(f"[ERROR] Invalid --base-url: {val}", file=sys.stderr)
            return 2
        os.environ["BASE_URL"] = val
    sanity_tests = [] if args.skip_sanity else find_sanity_tests(args.filters)
    tests = [] if args.sanity_only else find_tests(args.filters)
    total_count = len(sanity_tests) + len(tests)
    if total_count == 0:
        print("No test files found.")
        return 1

    if args.headless:
        os.environ["WORKFLOW_HEADLESS"] = "true"

    workers = max(1, int(args.workers))
    if workers > 1:
        try:
            cur_mail = int(os.getenv("WORKFLOW_EMAIL_TIMEOUT") or "0")
        except ValueError:
            cur_mail = 0
        if cur_mail < 120:
            os.environ["WORKFLOW_EMAIL_TIMEOUT"] = "120"

    import common as c  # noqa: E402
    sanity_bridge = _try_import_sanity_bridge()

    allure_dir = c.ALLURE_RESULTS_DIR
    if args.clean_allure:
        clean_allure_dir(allure_dir)
        print(f"Cleared Allure results in: {allure_dir}")

    total_start = time.monotonic()
    mode_label = (
        "subprocess"
        if args.subprocess
        else ("in-process/fresh-browser" if args.fresh_browser else "in-process/persistent-browser")
    )
    print(
        f"Running {total_count} workflow test(s) "
        f"(sanity={len(sanity_tests)}, runtime={len(tests)}, mode={mode_label}, "
        f"workers={workers}, headless={c.is_headless()}, excel={not args.no_excel}). "
        f"Failure logs: {LOG_DIR}\n"
    )

    if not args.no_excel and (sanity_tests or (tests and not args.subprocess)):
        all_tc_ids = [t.tc_id for t in sanity_tests] + [extract_test_case_id(f) for f in tests]
        c.validate_excel_test_ids(all_tc_ids)

    ordered_results: list[tuple[str, str]] = []
    outcomes: list[c.TestOutcome] = []
    global_completed = 0

    # Phase A: SanityTestingWorkflow (WF-TC002..WF-TC184) via isolated pytest single-session
    if sanity_tests and sanity_bridge is not None:
        sanity_meta = {t.rel_id: t for t in sanity_tests}

        def _on_sanity_event(evt: dict) -> None:
            nonlocal global_completed
            etype = evt.get("type")
            if etype == "info":
                print(f"{evt.get('message', '')}", flush=True)
            elif etype == "done":
                global_completed += 1
                sc = str(evt.get("script") or "")
                meta = sanity_meta.get(sc)
                label_name = (
                    f"{sanity_bridge._wf_short_prefix(meta.tc_id)}_{meta.func_name}"
                    if meta
                    else sc
                )
                st = str(evt.get("status") or "fail").lower()
                status_txt = "PASS" if st == "pass" else ("BLOCKED" if st == "blocked" else "FAIL")
                secs = float(evt.get("duration") or 0.0)
                print(f"[{global_completed}/{total_count}] {label_name} ... {status_txt} ({secs:.1f}s)", flush=True)

        excel_fb = ""
        if not args.no_excel:
            try:
                excel_fb = c._config_active_excel_and_sheet()[0]
            except Exception:
                excel_fb = ""

        sanity_res = sanity_bridge.run_sanity_batch(
            [t.rel_id for t in sanity_tests],
            headless=c.is_headless(),
            allure_dir=allure_dir,
            excel_fallback=excel_fb,
            log_dir=LOG_DIR,
            on_event=_on_sanity_event,
        )
        for rec in sanity_res.results:
            st = rec["status"]
            status_txt = "PASS" if st == "pass" else ("BLOCKED" if st == "blocked" else "FAIL")
            label_name = f"{sanity_bridge._wf_short_prefix(rec['tc_id'])}_{rec['func_name']}"
            ordered_results.append((label_name, status_txt))
        outcomes.extend(sanity_bridge.to_workflow_outcomes(sanity_res.results))

    # Phase B: Workflow Runtime Suite (WF-TC185..WF-TC247)
    results_by_name: dict[str, tuple[str, float]] = {}
    if tests:
        if args.subprocess:
            extra_env = {"WORKFLOW_HEADLESS": "true"} if args.headless else {}
            if workers == 1:
                for file in tests:
                    global_completed += 1
                    print(f"[{global_completed}/{total_count}] {file.stem} ... ", end="", flush=True)
                    status, secs = run_one_subprocess(file, extra_env=extra_env)
                    print(f"{status} ({secs:.1f}s)")
                    results_by_name[file.stem] = (status, secs)
            else:
                par_tests = [t for t in tests if not is_serial_test(t)]
                ser_tests = [t for t in tests if is_serial_test(t)]
                if par_tests:
                    with ThreadPoolExecutor(max_workers=min(workers, len(par_tests))) as pool:
                        fmap = {pool.submit(run_one_subprocess, f, extra_env): f for f in par_tests}
                        for fut in as_completed(fmap):
                            f = fmap[fut]
                            status, secs = fut.result()
                            global_completed += 1
                            print(f"[{global_completed}/{total_count}] {f.stem} ... {status} ({secs:.1f}s)", flush=True)
                            results_by_name[f.stem] = (status, secs)
                for f in ser_tests:
                    global_completed += 1
                    print(f"[{global_completed}/{total_count}] {f.stem} ... ", end="", flush=True)
                    status, secs = run_one_subprocess(f, extra_env=extra_env)
                    print(f"{status} ({secs:.1f}s)")
                    results_by_name[f.stem] = (status, secs)
        else:
            real_stdout = sys.stdout
            real_stderr = sys.stderr
            sys.stdout = _ThreadLocalStdout(real_stdout)
            sys.stderr = _ThreadLocalStdout(real_stderr)
            completed = global_completed
            completed_lock = threading.Lock()
            sessions_to_close: list[c.WorkflowSession] = []
            sessions_lock = threading.Lock()

            def _log_line(msg: str) -> None:
                with _PRINT_LOCK:
                    real_stdout.write(msg + "\n")
                    real_stdout.flush()

            try:
                if workers == 1:
                    worker_session = None
                    dl_dir = c.cfg.active_download_dir("worker_1")
                    for file in tests:
                        status, secs, outcome, worker_session = _run_in_process_one(
                            file,
                            worker_session,
                            dl_dir,
                            fresh_browser=args.fresh_browser,
                            no_excel=args.no_excel,
                        )
                        completed += 1
                        results_by_name[file.stem] = (status, secs)
                        if outcome is not None:
                            outcomes.append(outcome)
                        _log_line(f"[{completed}/{total_count}] {file.stem} ... {status} ({secs:.1f}s)")
                    if worker_session is not None:
                        sessions_to_close.append(worker_session)
                else:
                    par_tests = [t for t in tests if not is_serial_test(t)]
                    ser_tests = [t for t in tests if is_serial_test(t)]
                    reusable_serial_session = None

                    if par_tests:
                        n_workers = min(workers, len(par_tests))
                        _log_line(
                            f"Phase 1: Running {len(par_tests)} independent test(s) "
                            f"with {n_workers} persistent worker(s)..."
                        )
                        work_q: queue.Queue[Path] = queue.Queue()
                        for f in par_tests:
                            work_q.put(f)

                        def _worker_loop(worker_id: int) -> None:
                            nonlocal completed, reusable_serial_session
                            if worker_id > 1:
                                time.sleep(0.4 * (worker_id - 1))
                            sess = None
                            dl_dir = c.cfg.active_download_dir(f"worker_{worker_id}")
                            while True:
                                try:
                                    f = work_q.get_nowait()
                                except queue.Empty:
                                    break
                                status, secs, outcome, sess = _run_in_process_one(
                                    f,
                                    sess,
                                    dl_dir,
                                    fresh_browser=args.fresh_browser,
                                    no_excel=args.no_excel,
                                )
                                with completed_lock:
                                    completed += 1
                                    idx_now = completed
                                    results_by_name[f.stem] = (status, secs)
                                    if outcome is not None:
                                        outcomes.append(outcome)
                                _log_line(f"[{idx_now}/{total_count}] {f.stem} ... {status} ({secs:.1f}s)")
                                work_q.task_done()
                            if sess is not None:
                                with sessions_lock:
                                    if ser_tests and reusable_serial_session is None and not args.fresh_browser:
                                        reusable_serial_session = sess
                                    else:
                                        sessions_to_close.append(sess)

                        with ThreadPoolExecutor(max_workers=n_workers) as pool:
                            futs = [pool.submit(_worker_loop, wid) for wid in range(1, n_workers + 1)]
                            for fut in futs:
                                fut.result()

                        # Close excess parallel browsers before Phase 2 to free memory
                        with sessions_lock:
                            while sessions_to_close:
                                s = sessions_to_close.pop()
                                try:
                                    s.driver.quit()
                                except Exception:
                                    pass

                    if ser_tests:
                        _log_line(f"\nPhase 2: Running {len(ser_tests)} state-mutating test(s) serially...")
                        sess = reusable_serial_session
                        # Reuse the browser's actual configured download directory when carrying over a worker session
                        dl_dir = (
                            sess.download_dir
                            if (sess is not None and getattr(sess, "download_dir", None))
                            else c.cfg.active_download_dir("serial")
                        )
                        for f in ser_tests:
                            status, secs, outcome, sess = _run_in_process_one(
                                f,
                                sess,
                                dl_dir,
                                fresh_browser=args.fresh_browser,
                                no_excel=args.no_excel,
                            )
                            completed += 1
                            results_by_name[f.stem] = (status, secs)
                            if outcome is not None:
                                outcomes.append(outcome)
                            _log_line(f"[{completed}/{total_count}] {f.stem} ... {status} ({secs:.1f}s)")
                        if sess is not None:
                            sessions_to_close.append(sess)
            finally:
                sys.stdout = real_stdout
                sys.stderr = real_stderr
                for sess in sessions_to_close:
                    try:
                        sess.driver.quit()
                    except Exception:
                        pass

        ordered_results.extend((f.stem, results_by_name[f.stem][0]) for f in tests)

    if not args.no_excel and outcomes:
        c.write_results_batch(outcomes)

    if LOG_DIR.is_dir() and not any(LOG_DIR.iterdir()):
        try:
            LOG_DIR.rmdir()
        except OSError:
            pass

    passed = sum(1 for _, st in ordered_results if st == "PASS")
    blocked = [(name, st) for name, st in ordered_results if st == "BLOCKED"]
    failed = [(name, st) for name, st in ordered_results if st not in ("PASS", "BLOCKED")]
    total_elapsed = time.monotonic() - total_start

    print(
        f"\nCompleted in {total_elapsed:.1f}s | Passed: {passed}   "
        f"Blocked: {len(blocked)}   Failed/Timeout: {len(failed)}"
    )
    for name, status in blocked + failed:
        print(f"  {status:8} {name}   (see logs/{name}.log)")

    try:
        serve_target = os.path.relpath(allure_dir, Path.cwd())
    except ValueError:
        serve_target = str(allure_dir)
    print(f"\nAllure results directory: {allure_dir}")
    print(f"Generate HTML report with: allure serve {serve_target}")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
