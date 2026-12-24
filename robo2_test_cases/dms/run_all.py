"""
Fast, pytest-free test runner for the Robo2mation DMS test suite.

Modes:
    python run_all.py                        Fast persistent-browser mode (1 Chrome + 1 login, batched Excel)
    python run_all.py tc014 tc022            Run matching scripts in persistent-browser mode
    python run_all.py --workers 3            Parallel worker pool (isolated DOWNLOAD_DIRs + safe Excel batch)
    python run_all.py --headless --workers 3 Maximum speed headless parallel execution
    python run_all.py --isolated             Legacy 1-subprocess-per-test mode
    python run_all.py --no-excel             Skip Excel updates (fast dev/benchmarking runs)

Output of failed, blocked, or timed-out tests is saved in logs/<test file>.log
and Allure 2 results are written to allure-results/.
Keep the Excel file closed while this runs (unless --no-excel is passed).
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback

FOLDER = Path(__file__).resolve().parent
if str(FOLDER) not in sys.path:
    sys.path.insert(0, str(FOLDER))

LOG_DIR = FOLDER / "logs"
TIMEOUT_SECONDS = 600  # subprocess timeout for --isolated mode

# Tests that switch accounts (OTHER_USERNAME) or touch shared global lists run in the
# serial lane when --workers > 1 so concurrent workers never log each other out or race.
SERIAL_ONLY_PREFIXES = (
    "tc002_",  # attaches 18 files into Pending Documents
    "tc003_",  # previews Pending Documents
    "tc020_",  # switches to OTHER_USERNAME
    "tc021_",  # switches to OTHER_USERNAME
    "tc023_",  # reads Requested Downloads global list
    "tc032_",  # multi-row Excel + optional OTHER_USERNAME
    "tc033_",  # switches to OTHER_USERNAME
    "tc034_",  # switches to OTHER_USERNAME
    "tc051_",  # logs in as OTHER_USERNAME
    "tc080_",  # optional OTHER_USERNAME check
    "tc101_",  # Master Table Methods share /Chelsea/ & Maverick
    "tc102_",  # Master Table Methods share /Chelsea/ & Maverick
    "tc103_",  # Master Table Methods share /Chelsea/ & Maverick
    "tc104_",  # Master Table Methods share /Chelsea/ & Maverick
    "tc105_",  # Master Table Methods share /Chelsea/ & Maverick
    "tc106_",  # Master Table Methods share /Chelsea/ & Maverick
    "tc107_",  # Master Table Methods share /Chelsea/ & Maverick
    "tc108_",  # Master Table Methods share /Chelsea/ & Maverick
    "tc109_",  # Master Table Methods share /Chelsea/ & Maverick
    "tc110_",  # Master Table Methods share /Chelsea/ & Maverick
    "tc112_",  # Master Table Methods share /Chelsea/ & Maverick
    "tc125_",  # Saved Search 5-slot global limit
    "tc126_",  # Saved Search 5-slot global limit
    "tc127_",  # Maker-Checker switches accounts
    "tc128_",  # Maker-Checker switches accounts
    "tc130_",  # Maker-Checker switches accounts
    "tc131_",  # Maker-Checker switches accounts
)


def find_tests(filters: list[str]) -> list[Path]:
    files = sorted(FOLDER.glob("tc*.py"))
    if filters:
        low_filters = [f.lower() for f in filters]
        files = [f for f in files if any(f.name.lower().startswith(text) for text in low_filters)]
    return files


def extract_test_case_id(file_path: Path) -> str | None:
    try:
        text = file_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    m = re.search(r'TEST_CASE_ID\s*=\s*["\']([^"\']+)["\']', text)
    return m.group(1) if m else None


def is_serial_only(file_path: Path) -> bool:
    name = file_path.name.lower()
    return any(name.startswith(prefix) for prefix in SERIAL_ONLY_PREFIXES)


def _save_or_clean_log(stem: str, status: str, output: str) -> None:
    log_path = LOG_DIR / f"{stem}.log"
    if status == "PASS":
        log_path.unlink(missing_ok=True)
    else:
        LOG_DIR.mkdir(exist_ok=True)
        log_path.write_text(output, encoding="utf-8")


# =============================================================================
# Mode 1: Legacy Isolated Subprocess Mode (--isolated)
# =============================================================================

def run_one_isolated(file: Path) -> tuple[str, float]:
    """Run one test file in its own subprocess (original behavior)."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    start = time.time()
    output = ""
    try:
        result = subprocess.run(
            [sys.executable, file.name],
            cwd=FOLDER,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_SECONDS,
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
        if isinstance(exc.output, bytes):
            output = exc.output.decode("utf-8", errors="replace")
        else:
            output = exc.output or ""

    _save_or_clean_log(file.stem, status, output)
    return status, time.time() - start


# =============================================================================
# Mode 2 & 3: Persistent Browser Worker (reuses 1 Chrome + 1 Login per worker)
# =============================================================================

def _load_test_module(file_path: Path):
    spec = importlib.util.spec_from_file_location(f"dms_test_{file_path.stem}", str(file_path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load spec for {file_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _status_label(outcome_status: str) -> str:
    if outcome_status == "passed":
        return "PASS"
    if outcome_status == "skipped":
        return "BLOCKED"
    return "FAIL"


def _run_worker_chunk(
    file_paths: list[str],
    worker_id: int,
    headless: bool,
) -> list[dict]:
    """Worker entrypoint: starts ONE Chrome browser and runs all assigned tests in sequence."""
    if headless:
        os.environ["DMS_HEADLESS"] = "true"
        os.environ["HEADLESS"] = "true"

    # Give each parallel worker an isolated download directory so downloads never collide
    if worker_id > 0:
        worker_dl = (FOLDER / "downloads" / f"worker_{worker_id}").resolve()
        worker_dl.mkdir(parents=True, exist_ok=True)
        os.environ["DOWNLOAD_DIR"] = str(worker_dl)

    import common as c  # noqa: E402

    session: c.DmsSession | None = None
    driver = None
    records: list[dict] = []

    def _ensure_session() -> c.DmsSession:
        nonlocal session, driver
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
        for raw_path in file_paths:
            path = Path(raw_path)
            buf = io.StringIO()
            t0 = time.time()
            outcome = None
            try:
                active_session = _ensure_session()
                ctx = c.RunnerContext(
                    shared_session=active_session,
                    defer_excel=True,
                    raise_exit=False,
                )
                c.set_runner_context(ctx)
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                    mod = _load_test_module(path)
                    if hasattr(mod, "main") and callable(mod.main):
                        mod.main()
                    else:
                        raise RuntimeError(f"{path.name} has no callable main()")
                outcome = ctx.last_outcome
            except Exception as exc:
                buf.write("\n" + traceback.format_exc())
                tc_id = extract_test_case_id(path) or path.stem
                outcome = c.TestOutcome(
                    test_case_id=tc_id,
                    status="broken",
                    excel_status="Fail",
                    actual=f"Runner Error - {type(exc).__name__}: {exc}",
                    seconds=time.time() - t0,
                    driver_broken=True,
                )
            finally:
                c.set_runner_context(None)

            if outcome is None:
                tc_id = extract_test_case_id(path) or path.stem
                outcome = c.TestOutcome(
                    test_case_id=tc_id,
                    status="broken",
                    excel_status="Fail",
                    actual="Test exited without calling run_dms_test()",
                    seconds=time.time() - t0,
                )

            if outcome.driver_broken:
                try:
                    if driver:
                        driver.quit()
                except Exception:
                    pass
                driver = None
                session = None

            label = _status_label(outcome.status)
            _save_or_clean_log(path.stem, label, buf.getvalue())
            records.append(
                {
                    "stem": path.stem,
                    "label": label,
                    "seconds": outcome.seconds,
                    "outcome": outcome,
                }
            )
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass

    return records


def _run_persistent_single(tests: list[Path], headless: bool, write_excel: bool) -> list[tuple[str, str]]:
    """Run all tests in-process reusing a single Chrome browser and login session."""
    if headless:
        os.environ["DMS_HEADLESS"] = "true"
        os.environ["HEADLESS"] = "true"

    import common as c  # noqa: E402

    if write_excel:
        tc_ids = [tid for tid in (extract_test_case_id(f) for f in tests) if tid]
        c.validate_excel_writable(tc_ids)

    driver, wait = c.start_browser()
    session = c.DmsSession(driver, wait, c.create_allure_reporter())
    results: list[tuple[str, str]] = []
    outcomes: list[c.TestOutcome] = []

    try:
        for number, path in enumerate(tests, start=1):
            print(f"[{number}/{len(tests)}] {path.stem} ... ", end="", flush=True)
            if not session.is_driver_alive():
                try:
                    driver.quit()
                except Exception:
                    pass
                driver, wait = c.start_browser()
                session = c.DmsSession(driver, wait, c.create_allure_reporter())

            buf = io.StringIO()
            t0 = time.time()
            outcome = None
            try:
                ctx = c.RunnerContext(
                    shared_session=session,
                    defer_excel=True,
                    raise_exit=False,
                )
                c.set_runner_context(ctx)
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                    mod = _load_test_module(path)
                    mod.main()
                outcome = ctx.last_outcome
            except Exception as exc:
                buf.write("\n" + traceback.format_exc())
                outcome = c.TestOutcome(
                    test_case_id=extract_test_case_id(path) or path.stem,
                    status="broken",
                    excel_status="Fail",
                    actual=f"Runner Error - {type(exc).__name__}: {exc}",
                    seconds=time.time() - t0,
                    driver_broken=True,
                )
            finally:
                c.set_runner_context(None)

            if outcome is None:
                outcome = c.TestOutcome(
                    test_case_id=extract_test_case_id(path) or path.stem,
                    status="broken",
                    excel_status="Fail",
                    actual="Test exited without calling run_dms_test()",
                    seconds=time.time() - t0,
                )

            label = _status_label(outcome.status)
            _save_or_clean_log(path.stem, label, buf.getvalue())
            print(f"{label} ({outcome.seconds:.1f}s)")
            results.append((path.stem, label))
            outcomes.append(outcome)

            if outcome.driver_broken:
                try:
                    driver.quit()
                except Exception:
                    pass
                driver, wait = c.start_browser()
                session = c.DmsSession(driver, wait, c.create_allure_reporter())
    finally:
        try:
            driver.quit()
        except Exception:
            pass
        if write_excel and outcomes:
            try:
                c.write_results_batch(outcomes)
            except Exception as exc:
                print(f"[!] Batch Excel write failed: {exc}")

    return results


def _run_parallel_workers(
    tests: list[Path],
    workers: int,
    headless: bool,
    write_excel: bool,
) -> list[tuple[str, str]]:
    """Run parallel-safe tests across N persistent-browser workers, then serial-only tests."""
    import common as c  # noqa: E402

    if write_excel:
        tc_ids = [tid for tid in (extract_test_case_id(f) for f in tests) if tid]
        c.validate_excel_writable(tc_ids)

    parallel_tests = [f for f in tests if not is_serial_only(f)]
    serial_tests = [f for f in tests if is_serial_only(f)]

    results: list[tuple[str, str]] = []
    outcomes: list[c.TestOutcome] = []
    completed = 0
    total = len(tests)

    if parallel_tests:
        worker_count = min(workers, len(parallel_tests))
        buckets: list[list[str]] = [[] for _ in range(worker_count)]
        for idx, f in enumerate(parallel_tests):
            buckets[idx % worker_count].append(str(f))

        print(
            f"Launching {worker_count} parallel persistent-browser worker(s) for "
            f"{len(parallel_tests)} parallel-safe test(s)..."
        )
        with ProcessPoolExecutor(max_workers=worker_count) as pool:
            future_map = {
                pool.submit(_run_worker_chunk, bucket, wid + 1, headless): wid + 1
                for wid, bucket in enumerate(buckets)
                if bucket
            }
            for future in as_completed(future_map):
                wid = future_map[future]
                for rec in future.result():
                    completed += 1
                    print(f"[{completed}/{total}] [W{wid}] {rec['stem']} ... {rec['label']} ({rec['seconds']:.1f}s)")
                    results.append((rec["stem"], rec["label"]))
                    outcomes.append(rec["outcome"])

    if serial_tests:
        print(f"\nRunning {len(serial_tests)} account/state-sensitive test(s) in serial persistent mode...")
        serial_records = _run_worker_chunk([str(f) for f in serial_tests], worker_id=0, headless=headless)
        for rec in serial_records:
            completed += 1
            print(f"[{completed}/{total}] [S] {rec['stem']} ... {rec['label']} ({rec['seconds']:.1f}s)")
            results.append((rec["stem"], rec["label"]))
            outcomes.append(rec["outcome"])

    if write_excel and outcomes:
        try:
            c.write_results_batch(outcomes)
        except Exception as exc:
            print(f"[!] Batch Excel write failed: {exc}")

    return results


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fast pytest-free runner for the Robo2mation DMS Selenium test suite."
    )
    parser.add_argument(
        "filters",
        nargs="*",
        help="Optional filename prefixes to run (e.g. tc014 tc022).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Number of persistent-browser workers (1 = fast sequential reuse, >1 = parallel pool).",
    )
    parser.add_argument(
        "--isolated",
        action="store_true",
        help="Legacy mode: spawn a separate Python subprocess + Chrome window per test.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run Chrome in headless mode for faster execution.",
    )
    parser.add_argument(
        "--suite",
        choices=("dms", "workflow", "report", "configurable", "all"),
        default="dms",
        help="Target suite to run from terminal (default: dms; 'workflow' includes SanityTestingWorkflow; 'all' runs every suite).",
    )
    parser.add_argument(
        "--no-excel",
        action="store_true",
        help="Skip Excel validation and updates (useful for quick local benchmarking).",
    )
    parser.add_argument(
        "--base-url",
        default="",
        help="Override target application BASE_URL (e.g. https://customer.robo2mation.com).",
    )
    return parser.parse_args(argv)


def _run_delegate_suite(suite_name: str, args: argparse.Namespace) -> int:
    runner_map = {
        "workflow": FOLDER / "workflow" / "run_all.py",
        "report": FOLDER / "report" / "run_all.py",
        "configurable": FOLDER / "configurable" / "run_all.py",
    }
    script = runner_map[suite_name]
    cmd = [sys.executable, "-u", str(script)]
    if args.headless:
        cmd.append("--headless")
    if args.no_excel:
        cmd.append("--no-excel")
    if getattr(args, "base_url", ""):
        cmd.extend(["--base-url", args.base_url])
    if args.workers > 1 and suite_name in ("workflow", "report"):
        cmd.extend(["--workers", str(args.workers)])
    if args.filters and args.suite != "all":
        cmd.extend(args.filters)
    print(f"\n{'=' * 68}\n>>> Running Suite: {suite_name.upper()} ({script.relative_to(FOLDER)})\n{'=' * 68}\n", flush=True)
    return subprocess.call(cmd, cwd=str(script.parent))


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)

    if args.base_url:
        from env_config import validate_base_url

        ok, val = validate_base_url(args.base_url)
        if not ok:
            print(f"[ERROR] Invalid --base-url: {val}", file=sys.stderr)
            return 2
        args.base_url = val
        os.environ["BASE_URL"] = val

    if args.suite in ("workflow", "report", "configurable"):
        return _run_delegate_suite(args.suite, args)

    if args.suite == "all":
        overall_rc = 0
        dms_argv = []
        if args.headless:
            dms_argv.append("--headless")
        if args.no_excel:
            dms_argv.append("--no-excel")
        if args.isolated:
            dms_argv.append("--isolated")
        if args.base_url:
            dms_argv.extend(["--base-url", args.base_url])
        if args.workers > 1:
            dms_argv.extend(["--workers", str(args.workers)])
        print(f"\n{'=' * 68}\n>>> Running Suite: DMS (run_all.py)\n{'=' * 68}\n", flush=True)
        if main(["--suite", "dms", *dms_argv]) != 0:
            overall_rc = 1
        for sub_suite in ("workflow", "report", "configurable"):
            if _run_delegate_suite(sub_suite, args) != 0:
                overall_rc = 1
        return overall_rc

    tests = find_tests(args.filters)
    if not tests:
        print("No test files found.")
        return 1

    suite_start = time.time()
    mode_desc = (
        "isolated subprocesses"
        if args.isolated
        else (f"{args.workers} parallel persistent workers" if args.workers > 1 else "persistent single browser")
    )
    print(f"Running {len(tests)} test(s) [{mode_desc}]. Failure logs: {LOG_DIR}\n")

    if args.isolated:
        if args.headless:
            os.environ["DMS_HEADLESS"] = "true"
            os.environ["HEADLESS"] = "true"
        results = []
        for number, file in enumerate(tests, start=1):
            print(f"[{number}/{len(tests)}] {file.stem} ... ", end="", flush=True)
            status, seconds = run_one_isolated(file)
            print(f"{status} ({seconds:.1f}s)")
            results.append((file.stem, status))
    elif args.workers > 1:
        results = _run_parallel_workers(
            tests,
            workers=args.workers,
            headless=args.headless,
            write_excel=not args.no_excel,
        )
    else:
        results = _run_persistent_single(
            tests,
            headless=args.headless,
            write_excel=not args.no_excel,
        )

    if LOG_DIR.is_dir() and not any(LOG_DIR.iterdir()):
        try:
            LOG_DIR.rmdir()
        except OSError:
            pass

    elapsed = time.time() - suite_start
    passed = sum(1 for _, st in results if st == "PASS")
    blocked = [(name, st) for name, st in results if st == "BLOCKED"]
    failed = [(name, st) for name, st in results if st not in ("PASS", "BLOCKED")]

    print(
        f"\nCompleted in {elapsed:.1f}s | Passed: {passed}   Blocked: {len(blocked)}   "
        f"Failed/Timeout: {len(failed)}"
    )
    for name, status in blocked + failed:
        print(f"  {status:8} {name}   (see logs/{name}.log)")

    allure_dir = FOLDER / (
        os.getenv("DMS_ALLURE_RESULTS_DIR")
        or os.getenv("ALLURE_RESULTS_DIR")
        or "allure-results"
    )
    print(f"\nAllure results directory: {allure_dir}")
    print("Generate HTML report with: allure serve allure-results")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
