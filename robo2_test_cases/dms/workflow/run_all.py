"""
Run the Workflow test scripts with one terminal command (no pytest required).

    python run_all.py                         run every wfXXX_*.py file sequentially
    python run_all.py wf185 wf188             run only the files whose name starts with these
    python run_all.py --workers 4             run independent tests in parallel (auto-serializes delegation tests)
    python run_all.py --headless --workers 4  run headless + parallel for maximum speed
    python run_all.py --clean-allure          clear stale allure-results before executing

Each test runs in its own process (its own Chrome window), so one broken test
cannot stop the others. Output of failed, blocked, or timed-out tests is saved
in logs/<test file>.log and Allure 2 results are written to ../allure-results/
(or WORKFLOW_ALLURE_RESULTS_DIR).
Keep the Excel file closed while this runs.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

FOLDER = Path(__file__).resolve().parent
PROJECT_ROOT = FOLDER.parent
LOG_DIR = FOLDER / "logs"
TIMEOUT_SECONDS = 600  # give up on one test after 10 minutes

# Tests that mutate shared account delegation/task state must run serially so they never affect sibling tests
SERIAL_TEST_PREFIXES: tuple[str, ...] = ("wf190_", "wf191_", "wf192_")


def find_tests(filters: list[str]) -> list[Path]:
    """Return sorted wfXXX_*.py test scripts, optionally filtered by filename prefix."""
    files = sorted(FOLDER.glob("wf[0-9]*.py"))
    if filters:
        files = [f for f in files if any(f.name.startswith(text) for text in filters)]
    return files


def resolve_allure_dir() -> Path:
    """Resolve the Allure results directory matching workflow/common.py."""
    raw = os.getenv("WORKFLOW_ALLURE_RESULTS_DIR") or os.getenv("ALLURE_RESULTS_DIR")
    if raw is None:
        try:
            from dotenv import dotenv_values
        except ImportError:
            dotenv_values = None
        if dotenv_values is not None:
            for env_file in (FOLDER / ".env.workflow", PROJECT_ROOT / ".env"):
                if env_file.is_file():
                    vals = dotenv_values(env_file)
                    val = vals.get("WORKFLOW_ALLURE_RESULTS_DIR") or vals.get("ALLURE_RESULTS_DIR")
                    if val is not None:
                        raw = val
                        break
    path = Path(raw if raw is not None else "allure-results")
    return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()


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


def run_one(file: Path, extra_env: dict[str, str] | None = None) -> tuple[str, float]:
    """Run one test file. Save log only if non-passing. Returns (status, seconds)."""
    log_path = LOG_DIR / f"{file.stem}.log"
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    if extra_env:
        env.update(extra_env)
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

    if status == "PASS":
        log_path.unlink(missing_ok=True)
    else:
        LOG_DIR.mkdir(exist_ok=True)
        log_path.write_text(output, encoding="utf-8")

    return status, time.time() - start


def _is_serial_test(file: Path) -> bool:
    return file.name.startswith(SERIAL_TEST_PREFIXES)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Robo2mation Workflow Selenium tests.")
    parser.add_argument(
        "filters",
        nargs="*",
        help="Optional filename prefixes (e.g., wf185 wf188).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Parallel worker processes for independent tests (default: 1; delegation tests always run serially).",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run Chrome in headless mode (sets WORKFLOW_HEADLESS=true).",
    )
    parser.add_argument(
        "--clean-allure",
        action="store_true",
        help="Clear allure-results directory before starting the run.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Discover and execute Workflow test scripts, supporting safe parallel execution."""
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    tests = find_tests(args.filters)
    if not tests:
        print("No test files found.")
        return 1

    allure_dir = resolve_allure_dir()
    if args.clean_allure:
        clean_allure_dir(allure_dir)
        print(f"Cleared Allure results in: {allure_dir}")

    extra_env: dict[str, str] = {}
    if args.headless:
        extra_env["WORKFLOW_HEADLESS"] = "true"

    workers = max(1, int(args.workers))
    if workers > 1:
        # Parallel runs queue multiple emails onto the server's 60s mail cron;
        # ensure a generous upper timeout (poll still exits immediately when email arrives).
        current_mail_timeout = 0
        try:
            current_mail_timeout = int(os.getenv("WORKFLOW_EMAIL_TIMEOUT") or "0")
        except ValueError:
            current_mail_timeout = 0
        if current_mail_timeout < 120:
            extra_env["WORKFLOW_EMAIL_TIMEOUT"] = "120"
    total_start = time.time()
    print(
        f"Running {len(tests)} test(s) (workers={workers}, headless={args.headless}). "
        f"Failure logs will be saved in: {LOG_DIR}\n"
    )

    results_by_name: dict[str, tuple[str, float]] = {}

    if workers == 1:
        for number, file in enumerate(tests, start=1):
            print(f"[{number}/{len(tests)}] {file.stem} ... ", end="", flush=True)
            status, seconds = run_one(file, extra_env=extra_env)
            print(f"{status} ({seconds:.0f}s)")
            results_by_name[file.stem] = (status, seconds)
    else:
        parallel_tests = [t for t in tests if not _is_serial_test(t)]
        serial_tests = [t for t in tests if _is_serial_test(t)]

        completed = 0
        if parallel_tests:
            print(
                f"Phase 1: Running {len(parallel_tests)} independent test(s) "
                f"with {min(workers, len(parallel_tests))} worker(s)..."
            )
            with ThreadPoolExecutor(max_workers=min(workers, len(parallel_tests))) as pool:
                future_map = {}
                for idx, file in enumerate(parallel_tests):
                    if idx > 0:
                        time.sleep(1.5)
                    future_map[pool.submit(run_one, file, extra_env)] = file
                for fut in as_completed(future_map):
                    file = future_map[fut]
                    status, seconds = fut.result()
                    completed += 1
                    print(f"[{completed}/{len(tests)}] {file.stem} ... {status} ({seconds:.0f}s)", flush=True)
                    results_by_name[file.stem] = (status, seconds)

        if serial_tests:
            print(f"\nPhase 2: Running {len(serial_tests)} state-mutating test(s) serially...")
            for file in serial_tests:
                completed += 1
                print(f"[{completed}/{len(tests)}] {file.stem} ... ", end="", flush=True)
                status, seconds = run_one(file, extra_env=extra_env)
                print(f"{status} ({seconds:.0f}s)")
                results_by_name[file.stem] = (status, seconds)

    if LOG_DIR.is_dir() and not any(LOG_DIR.iterdir()):
        try:
            LOG_DIR.rmdir()
        except OSError:
            pass

    ordered_results = [(f.stem, results_by_name[f.stem][0]) for f in tests]
    passed = sum(1 for _, st in ordered_results if st == "PASS")
    blocked = [(name, st) for name, st in ordered_results if st == "BLOCKED"]
    failed = [(name, st) for name, st in ordered_results if st not in ("PASS", "BLOCKED")]
    total_elapsed = time.time() - total_start

    print(
        f"\nPassed: {passed}   Blocked: {len(blocked)}   Failed/Timeout: {len(failed)}   "
        f"Total time: {total_elapsed:.0f}s"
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
