"""
High-speed runner for the Robo2mation Report test suite (no pytest).

Examples:
    python run_all.py                          # Persistent Chrome + smart role grouping + batched Excel save
    python run_all.py --headless --workers 2   # Run across 2 parallel headless Chrome workers
    python run_all.py rep001 rep024 rep076     # Run only matching test prefixes
    python run_all.py --keep-order             # Run strictly in numeric rep001..rep102 order
    python run_all.py --subprocess             # Legacy 1-process-per-test mode
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
import io
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import threading
import time

FOLDER = Path(__file__).resolve().parent
PROJECT_ROOT = FOLDER.parent
for _p in (str(PROJECT_ROOT), str(FOLDER)):
    while _p in sys.path:
        sys.path.remove(_p)
    sys.path.insert(0, _p)

LOG_DIR = FOLDER / "logs"
TIMEOUT_SECONDS = 600
_PRINT_LOCK = threading.Lock()
_STREAM_LOCAL = threading.local()


class _ThreadLocalStream:
    """Thread-safe stdout/stderr proxy so parallel worker threads capture logs without colliding."""

    def __init__(self, fallback):
        self._fallback = fallback

    def _target(self):
        return getattr(_STREAM_LOCAL, "buf", None) or self._fallback

    def write(self, s):
        return self._target().write(s)

    def flush(self):
        return self._target().flush()

    def __getattr__(self, name):
        return getattr(self._fallback, name)


@contextmanager
def _install_thread_local_streams():
    orig_out, orig_err = sys.stdout, sys.stderr
    sys.stdout = _ThreadLocalStream(orig_out)
    sys.stderr = _ThreadLocalStream(orig_err)
    try:
        yield orig_out
    finally:
        sys.stdout, sys.stderr = orig_out, orig_err


@contextmanager
def _capture_thread_output(buf: io.StringIO):
    prev = getattr(_STREAM_LOCAL, "buf", None)
    _STREAM_LOCAL.buf = buf
    try:
        yield
    finally:
        _STREAM_LOCAL.buf = prev


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Robo2mation Report Selenium test scripts.")
    parser.add_argument(
        "filters",
        nargs="*",
        help="Optional filename or test ID prefixes (e.g. rep001 rep076 REP-TC024).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=int(os.getenv("REPORT_WORKERS", "1") or "1"),
        help="Number of parallel Chrome worker sessions (default: 1).",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run Chrome in headless=new mode.",
    )
    parser.add_argument(
        "--no-excel",
        action="store_true",
        help="Skip Excel pre-flight validation and result writing.",
    )
    parser.add_argument(
        "--keep-order",
        action="store_true",
        help="Execute strictly in numeric rep001..rep102 order instead of grouping by user role.",
    )
    parser.add_argument(
        "--fresh-browser",
        action="store_true",
        help="Start a fresh Chrome session per test (still batches Excel writes).",
    )
    parser.add_argument(
        "--subprocess",
        action="store_true",
        help="Run each script in an isolated Python subprocess (legacy mode).",
    )
    parser.add_argument(
        "--base-url",
        default="",
        help="Override target application BASE_URL (e.g. https://customer.robo2mation.com).",
    )
    return parser.parse_args(argv)


def find_tests(filters: list[str] | None = None) -> list[Path]:
    """Return sorted repXXX_*.py test scripts, optionally filtered by prefix or REP-TC ID."""
    files = sorted(FOLDER.glob("rep[0-9]*.py"))
    if not filters:
        return files
    norm_filters = []
    for raw in filters:
        token = raw.strip().lower()
        if token.startswith("rep-tc"):
            token = "rep" + token[6:]
        norm_filters.append(token)
    return [
        f for f in files
        if any(f.name.lower().startswith(tok) or tok in f.stem.lower() for tok in norm_filters)
    ]


def inspect_script_metadata(path: Path) -> tuple[str, list[str]]:
    """Extract (TEST_CASE_ID, role_keys_used) from a repXXX_*.py file."""
    src = path.read_text(encoding="utf-8", errors="ignore")
    m = re.search(r'TEST_CASE_ID\s*=\s*["\'](REP-TC\d+)["\']', src)
    tc_id = m.group(1) if m else path.stem.upper()
    roles = re.findall(r'login_as_role\(\s*["\']([^"\']+)["\']\s*\)', src)
    return tc_id, roles


def order_by_user_session(files: list[Path]) -> list[Path]:
    """
    Group single-user read-only report tests by resolved account username so a persistent
    session logs in once per user instead of switching back and forth 30+ times.
    """
    import report.report_config as rcfg

    buckets: dict[str, list[Path]] = {}
    multi_role: list[Path] = []
    for f in files:
        _tc_id, roles = inspect_script_metadata(f)
        unique_users = []
        for r in roles:
            try:
                uname = rcfg.get_profile(r).username.strip().casefold()
            except Exception:
                uname = f"role:{r}"
            if uname not in unique_users:
                unique_users.append(uname)
        if len(unique_users) == 1:
            buckets.setdefault(unique_users[0], []).append(f)
        else:
            multi_role.append(f)

    # Run largest bucket (manager/admin ~80 tests) first, then remaining single-user buckets, then multi-role
    ordered: list[Path] = []
    for _user, group in sorted(buckets.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        ordered.extend(group)
    ordered.extend(multi_role)
    return ordered


def resolve_allure_dir() -> Path:
    import report.report_config as rcfg

    return rcfg.ALLURE_RESULTS_DIR


def _save_log(stem: str, status: str, output: str) -> None:
    log_path = LOG_DIR / f"{stem}.log"
    if status == "PASS":
        log_path.unlink(missing_ok=True)
    else:
        LOG_DIR.mkdir(exist_ok=True)
        log_path.write_text(output, encoding="utf-8")


def run_one_subprocess(file: Path) -> tuple[str, float]:
    """Legacy isolated subprocess runner."""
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
        output = (
            exc.output.decode("utf-8", errors="replace")
            if isinstance(exc.output, bytes)
            else (exc.output or "")
        )

    _save_log(file.stem, status, output)
    return status, time.time() - start


def _run_worker_batch(
    worker_idx: int,
    batch: list[tuple[int, Path]],
    total_count: int,
    fresh_browser: bool,
    no_excel: bool,
):
    """Execute a partition of report scripts inside one worker thread with a shared Chrome session."""
    import common as c

    worker_dl_dir = Path(c.DOWNLOAD_DIR).resolve() / f"worker_{worker_idx}"
    worker_dl_dir.mkdir(parents=True, exist_ok=True)

    session: c.ReportSession | None = None
    records = []

    def _ensure_session() -> c.ReportSession:
        nonlocal session
        if session is not None and session.is_driver_alive():
            return session
        if session is not None:
            try:
                session.driver.quit()
            except Exception:
                pass
        drv, wt = c.start_browser(download_dir=worker_dl_dir)
        session = c.ReportSession(drv, wt, c.create_allure_reporter(), download_dir=worker_dl_dir)
        return session

    try:
        for seq_num, file in batch:
            start_t = time.time()
            buf = io.StringIO()
            outcome = None
            status = "FAIL"
            try:
                active_session = None if fresh_browser else _ensure_session()
                ctx = c.RunnerContext(
                    shared_session=active_session,
                    defer_excel=True,
                    skip_excel_check=True,
                    raise_exit=False,
                )
                c.set_runner_context(ctx)
                with _capture_thread_output(buf):
                    runpy.run_path(str(file), run_name="__main__")
                outcome = ctx.last_outcome
                if outcome is not None:
                    if outcome.status == "passed":
                        status = "PASS"
                    elif outcome.status == "skipped":
                        status = "BLOCKED"
                    else:
                        status = "FAIL"
            except BaseException as exc:
                buf.write(f"\nUnhandled runner error: {exc}\n")
                status = "FAIL"
            finally:
                c.set_runner_context(None)

            elapsed = time.time() - start_t
            _save_log(file.stem, status, buf.getvalue())
            with _PRINT_LOCK:
                print(f"[{seq_num}/{total_count}] {file.stem} ... {status} ({elapsed:.1f}s)", flush=True)
            records.append((file, status, elapsed, outcome))
    finally:
        if session is not None:
            try:
                session.driver.quit()
            except Exception:
                pass
        shutil.rmtree(worker_dl_dir, ignore_errors=True)

    return records


def partition_round_robin(items: list[tuple[int, Path]], workers: int) -> list[list[tuple[int, Path]]]:
    if workers <= 1:
        return [items]
    # Contiguous slices preserve role-grouping per worker so each worker minimizes logins!
    n = len(items)
    k = min(workers, n)
    base, rem = divmod(n, k)
    chunks = []
    pos = 0
    for i in range(k):
        size = base + (1 if i < rem else 0)
        chunks.append(items[pos : pos + size])
        pos += size
    return chunks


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
        os.environ["REPORT_HEADLESS"] = "1"
        os.environ["HEADLESS"] = "1"

    canonical_files = find_tests(args.filters)
    if not canonical_files:
        print("No test files found.")
        return 1

    suite_start = time.time()

    if args.subprocess:
        print(f"Running {len(canonical_files)} test(s) in legacy subprocess mode. Logs: {LOG_DIR}\n")
        results = []
        for idx, file in enumerate(canonical_files, start=1):
            print(f"[{idx}/{len(canonical_files)}] {file.stem} ... ", end="", flush=True)
            st, secs = run_one_subprocess(file)
            print(f"{st} ({secs:.1f}s)")
            results.append((file.stem, st))
    else:
        import common as c

        tc_ids = [inspect_script_metadata(f)[0] for f in canonical_files]
        if not args.no_excel:
            c.validate_excel_test_ids(tc_ids)

        exec_files = canonical_files if args.keep_order else order_by_user_session(canonical_files)
        numbered = list(enumerate(exec_files, start=1))
        workers = max(1, min(args.workers, len(numbered)))
        mode_desc = "fresh-browser" if args.fresh_browser else "persistent-session"
        order_desc = "numeric-order" if args.keep_order else "role-grouped"
        print(
            f"Running {len(numbered)} test(s) [{mode_desc}, {order_desc}, workers={workers}]. "
            f"Failure logs: {LOG_DIR}\n"
        )

        chunks = partition_round_robin(numbered, workers)
        raw_records = []
        with _install_thread_local_streams():
            if workers == 1:
                raw_records.extend(
                    _run_worker_batch(1, chunks[0], len(numbered), args.fresh_browser, args.no_excel)
                )
            else:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futures = [
                        pool.submit(
                            _run_worker_batch,
                            w_idx,
                            chunk,
                            len(numbered),
                            args.fresh_browser,
                            args.no_excel,
                        )
                        for w_idx, chunk in enumerate(chunks, start=1)
                    ]
                    for fut in as_completed(futures):
                        raw_records.extend(fut.result())

        # Sort outcomes back into canonical rep001..rep102 order for summary & Excel batch save
        by_name = {file.name: (file.stem, st, outcome) for file, st, _sec, outcome in raw_records}
        results = []
        outcomes_to_write = []
        for f in canonical_files:
            stem, st, outcome = by_name[f.name]
            results.append((stem, st))
            if outcome is not None:
                outcomes_to_write.append(outcome)

        if not args.no_excel and outcomes_to_write:
            c.write_results_batch(outcomes_to_write)

    if LOG_DIR.is_dir() and not any(LOG_DIR.iterdir()):
        try:
            LOG_DIR.rmdir()
        except OSError:
            pass

    total_secs = time.time() - suite_start
    passed = sum(1 for _, st in results if st == "PASS")
    blocked = [(name, st) for name, st in results if st == "BLOCKED"]
    failed = [(name, st) for name, st in results if st not in ("PASS", "BLOCKED")]

    print(
        f"\nCompleted in {total_secs:.1f}s | "
        f"Passed: {passed}   Blocked: {len(blocked)}   Failed/Timeout: {len(failed)}"
    )
    for name, status in blocked + failed:
        print(f"  {status:8} {name}   (see logs/{name}.log)")

    allure_dir = resolve_allure_dir()
    try:
        serve_target = os.path.relpath(allure_dir, Path.cwd())
    except ValueError:
        serve_target = str(allure_dir)
    print(f"\nAllure results directory: {allure_dir}")
    print(f"Generate HTML report with: allure serve {serve_target}")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
