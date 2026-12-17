"""
High-speed runner for the Robo2mation Configurable test suite (no pytest).

Examples:
    python run_all.py                        # Persistent Chrome (con001-con028) + isolated SSO (con029) + batched Excel
    python run_all.py --skip-sso --headless  # Unattended headless run excluding interactive Microsoft SSO
    python run_all.py con001 con007 con024   # Run only matching test prefixes
    python run_all.py --fresh-browser        # Fresh Chrome per test (still batches Excel writes)
    python run_all.py --subprocess           # Legacy 1-process-per-test mode
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import time
import traceback

FOLDER = Path(__file__).resolve().parent
PROJECT_ROOT = FOLDER.parent
for _p in (str(PROJECT_ROOT), str(FOLDER)):
    while _p in sys.path:
        sys.path.remove(_p)
    sys.path.insert(0, _p)

LOG_DIR = FOLDER / "logs"
TIMEOUT_SECONDS = 300
SSO_SCRIPT_PREFIXES = ("con029",)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Robo2mation Configurable Selenium test scripts.")
    parser.add_argument(
        "filters",
        nargs="*",
        help="Optional filename or test ID prefixes (e.g. con001 con020 CON-TC024).",
    )
    parser.add_argument("--headless", action="store_true", help="Run Chrome in headless=new mode.")
    parser.add_argument("--no-excel", action="store_true", help="Skip Excel validation and writing.")
    parser.add_argument("--skip-sso", action="store_true", help="Skip con029_login_with_microsoft.py.")
    parser.add_argument(
        "--fresh-browser",
        action="store_true",
        help="Start a fresh Chrome session per test (still batches Excel writes).",
    )
    parser.add_argument(
        "--subprocess",
        action="store_true",
        help="Run each script in an isolated Python subprocess.",
    )
    parser.add_argument(
        "--base-url",
        default="",
        help="Override target application BASE_URL (e.g. https://customer.robo2mation.com).",
    )
    return parser.parse_args(argv)


def find_tests(filters: list[str] | None = None, *, skip_sso: bool = False) -> list[Path]:
    files = sorted(FOLDER.glob("con[0-9]*.py"))
    if skip_sso:
        files = [f for f in files if not f.name.lower().startswith(SSO_SCRIPT_PREFIXES)]
    if not filters:
        return files
    norm = []
    for raw in filters:
        token = raw.strip().lower()
        if token.startswith("con-tc"):
            token = "con" + token[6:]
        norm.append(token)
    return [f for f in files if any(f.name.lower().startswith(t) or t in f.stem.lower() for t in norm)]


def extract_test_case_id(path: Path) -> str:
    src = path.read_text(encoding="utf-8", errors="ignore")
    m = re.search(r'TEST_CASE_ID\s*=\s*["\'](CON-TC\d+)["\']', src)
    return m.group(1) if m else path.stem.upper()


def is_sso_script(path: Path) -> bool:
    return path.name.lower().startswith(SSO_SCRIPT_PREFIXES)


def _save_log(stem: str, status: str, output: str) -> None:
    log_path = LOG_DIR / f"{stem}.log"
    if status == "PASS":
        log_path.unlink(missing_ok=True)
    else:
        LOG_DIR.mkdir(exist_ok=True)
        log_path.write_text(output, encoding="utf-8")


def _run_subprocess(file: Path) -> tuple[str, float]:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    start = time.time()
    output = ""
    try:
        res = subprocess.run(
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
        output = res.stdout or ""
        status = "PASS" if res.returncode == 0 else ("BLOCKED" if res.returncode == 2 else "FAIL")
    except subprocess.TimeoutExpired as exc:
        status = "TIMEOUT"
        output = exc.output.decode("utf-8", errors="replace") if isinstance(exc.output, bytes) else (exc.output or "")
    _save_log(file.stem, status, output)
    return status, time.time() - start


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.base_url:
        from env_config import validate_base_url

        ok, val = validate_base_url(args.base_url)
        if not ok:
            print(f"[ERROR] Invalid --base-url: {val}", file=sys.stderr)
            return 2
        os.environ["BASE_URL"] = val
    if args.headless:
        os.environ["CONFIGURABLE_HEADLESS"] = "1"
        os.environ["HEADLESS"] = "1"

    tests = find_tests(args.filters, skip_sso=args.skip_sso)
    if not tests:
        print("No Configurable test files found.")
        return 1

    suite_start = time.time()
    results: list[tuple[str, str]] = []

    if args.subprocess:
        print(f"Running {len(tests)} test(s) in subprocess mode. Logs: {LOG_DIR}\n")
        for idx, file in enumerate(tests, start=1):
            print(f"[{idx}/{len(tests)}] {file.stem} ... ", end="", flush=True)
            st, secs = _run_subprocess(file)
            print(f"{st} ({secs:.1f}s)")
            results.append((file.stem, st))
    else:
        from configurable import common as c
        from configurable import configurable_config as cfg

        # Guarantee `import common` inside conXXX_*.py resolves to configurable/common.py
        sys.modules["common"] = c
        sys.modules["configurable_config"] = cfg

        tc_ids = [extract_test_case_id(f) for f in tests]
        if not args.no_excel:
            c.validate_excel_test_ids(tc_ids)

        mode_desc = "fresh-browser" if args.fresh_browser else "persistent-session"
        print(f"Running {len(tests)} Configurable test(s) [{mode_desc}]. Failure logs: {LOG_DIR}\n")

        dl_dir = Path(cfg.DOWNLOAD_DIR).resolve() / "configurable_run"
        dl_dir.mkdir(parents=True, exist_ok=True)
        os.environ["CONFIGURABLE_WORKER_DOWNLOAD_DIR"] = str(dl_dir)

        session: c.ConfigurableSession | None = None
        outcomes: list[c.TestOutcome] = []

        def _ensure_session() -> c.ConfigurableSession:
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

        interrupted = False
        try:
            for idx, file in enumerate(tests, start=1):
                start_t = time.time()
                buf = io.StringIO()
                status = "FAIL"
                outcome = None
                sso = is_sso_script(file)

                try:
                    # con029 always uses its dedicated SSO profile browser; never reuse shared Chrome for SSO
                    active_session = None if (args.fresh_browser or sso) else _ensure_session()
                    ctx = c.RunnerContext(
                        shared_session=active_session,
                        defer_excel=True,
                        raise_exit=False,
                    )
                    c.set_runner_context(ctx)
                    with redirect_stdout(buf), redirect_stderr(buf):
                        runpy.run_path(str(file), run_name="__main__")
                    outcome = ctx.last_outcome
                    if outcome is not None:
                        status = (
                            "PASS"
                            if outcome.status == "passed"
                            else ("BLOCKED" if outcome.status == "skipped" else "FAIL")
                        )
                        outcomes.append(outcome)
                except KeyboardInterrupt:
                    print(f"[{idx}/{len(tests)}] {file.stem} ... INTERRUPTED", flush=True)
                    print("\nInterrupted by user.")
                    interrupted = True
                    break
                except Exception as exc:
                    buf.write(f"\nUnhandled runner error ({type(exc).__name__}): {exc}\n{traceback.format_exc()}\n")
                    status = "FAIL"
                finally:
                    c.set_runner_context(None)

                elapsed = time.time() - start_t
                _save_log(file.stem, status, buf.getvalue())
                print(f"[{idx}/{len(tests)}] {file.stem} ... {status} ({elapsed:.1f}s)", flush=True)
                results.append((file.stem, status))
        finally:
            if session is not None:
                try:
                    session.driver.quit()
                except Exception:
                    pass
            shutil.rmtree(dl_dir, ignore_errors=True)
            os.environ.pop("CONFIGURABLE_WORKER_DOWNLOAD_DIR", None)

        if not args.no_excel and outcomes:
            c.write_results_batch(outcomes)
        if interrupted:
            return 130

    if LOG_DIR.is_dir() and not any(LOG_DIR.iterdir()):
        try:
            LOG_DIR.rmdir()
        except OSError:
            pass

    total_secs = time.time() - suite_start
    passed = sum(1 for _, st in results if st == "PASS")
    blocked = [(n, st) for n, st in results if st == "BLOCKED"]
    failed = [(n, st) for n, st in results if st not in ("PASS", "BLOCKED")]

    print(
        f"\nCompleted in {total_secs:.1f}s | "
        f"Passed: {passed}   Blocked: {len(blocked)}   Failed/Timeout: {len(failed)}"
    )
    for name, st in blocked + failed:
        print(f"  {st:8} {name}   (see logs/{name}.log)")

    from configurable import configurable_config as cfg

    allure_dir = cfg.ALLURE_RESULTS_DIR
    try:
        serve_target = os.path.relpath(allure_dir, Path.cwd())
    except ValueError:
        serve_target = str(allure_dir)
    print(f"\nAllure results directory: {allure_dir}")
    print(f"Generate HTML report with: allure serve {serve_target}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
