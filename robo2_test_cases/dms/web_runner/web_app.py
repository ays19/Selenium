import os
import queue
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REPORTS_DIR = Path(os.environ.get("WEB_REPORTS_DIR", "/app/web_reports"))
REPORTS_DIR.mkdir(parents=True, exist_ok=True)

SHARED_DOWNLOADS = Path(os.environ.get("SELENIUM_SHARED_DOWNLOADS", "/shared/downloads"))
SHARED_DOWNLOADS.mkdir(parents=True, exist_ok=True)
try:
    os.chmod(SHARED_DOWNLOADS, 0o777)
except OSError:
    pass

WEB_USERNAME = os.environ.get("WEB_USERNAME", "").strip()
WEB_PASSWORD = os.environ.get("WEB_PASSWORD", "").strip()

security = HTTPBasic(auto_error=False)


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


SUITE_CONFIG = {
    "dms": {
        "label": "DMS Core",
        "dir": PROJECT_ROOT,
        "pattern": "tc*.py",
        "runner": PROJECT_ROOT / "run_all.py",
    },
    "configurable": {
        "label": "Configurable",
        "dir": PROJECT_ROOT / "configurable",
        "pattern": "con*.py",
        "runner": None,  # Runs selected or all con*.py scripts sequentially
    },
    "report": {
        "label": "Report",
        "dir": PROJECT_ROOT / "report",
        "pattern": "rep*.py",
        "runner": PROJECT_ROOT / "report" / "run_all.py",
    },
    "workflow": {
        "label": "Workflow",
        "dir": PROJECT_ROOT / "workflow",
        "pattern": "wf*.py",
        "runner": PROJECT_ROOT / "workflow" / "run_all.py",
    },
}


def discover_suites() -> Dict[str, dict]:
    result = {}
    for key, cfg in SUITE_CONFIG.items():
        suite_dir: Path = cfg["dir"]
        tests: List[str] = []
        if suite_dir.exists():
            tests = sorted(p.name for p in suite_dir.glob(cfg["pattern"]) if p.is_file())
        runner_path: Optional[Path] = cfg["runner"]
        result[key] = {
            "key": key,
            "label": cfg["label"],
            "has_runner": bool(runner_path and runner_path.exists()),
            "tests": tests,
        }
    return result


@dataclass
class TestJob:
    job_id: str
    suite: str
    mode: str  # "tests" or "suite"
    tests: List[str]
    extra_args: List[str] = field(default_factory=list)
    status: str = "queued"  # queued | running | passed | failed | stopped
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).strftime("%H:%M:%S UTC"))
    started_ts: Optional[float] = None
    finished_ts: Optional[float] = None
    return_code: Optional[int] = None
    report_url: Optional[str] = None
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
            "status": self.status,
            "created_at": self.created_at,
            "duration_sec": duration,
            "return_code": self.return_code,
            "report_url": self.report_url,
            "queue_position": queue_position,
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

    def enqueue(self, suite: str, mode: str, tests: List[str], extra_args: List[str]) -> TestJob:
        job_id = uuid.uuid4().hex[:10]
        job = TestJob(
            job_id=job_id,
            suite=suite,
            mode=mode,
            tests=tests,
            extra_args=extra_args,
        )
        with self.lock:
            self.jobs[job_id] = job
            self.job_order.insert(0, job_id)
            # Keep memory bounded to last 50 jobs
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
                os.killpg(os.getpgid(job.process.pid), signal.SIGTERM)
            except Exception:
                try:
                    job.process.terminate()
                except Exception:
                    pass
            return True
        return False

    def _build_commands(self, job: TestJob) -> List[tuple]:
        cfg = SUITE_CONFIG[job.suite]
        suite_dir: Path = cfg["dir"]
        runner: Optional[Path] = cfg["runner"]

        if job.mode == "suite":
            if runner and runner.exists():
                return [([sys.executable, "-u", str(runner), *job.extra_args], suite_dir)]
            # Fallback for suites without run_all.py (e.g. configurable/)
            all_tests = sorted(p for p in suite_dir.glob(cfg["pattern"]) if p.is_file())
            return [([sys.executable, "-u", str(p), *job.extra_args], suite_dir) for p in all_tests]

        cmds = []
        for test_name in job.tests:
            safe_name = Path(test_name).name
            test_path = suite_dir / safe_name
            if not test_path.exists():
                raise FileNotFoundError(f"Test script not found: {safe_name}")
            cmds.append(([sys.executable, "-u", str(test_path), *job.extra_args], suite_dir))
        return cmds

    def _generate_allure_report(self, job: TestJob) -> Optional[str]:
        if not shutil.which("allure"):
            job.append_log("[INFO] Allure CLI not found; skipping HTML report generation.")
            return None

        temp_results = Path(f"/tmp/allure_job_{job.job_id}")
        if temp_results.exists():
            shutil.rmtree(temp_results, ignore_errors=True)
        temp_results.mkdir(parents=True, exist_ok=True)

        # Collect any allure result files written during this job across all suites
        candidate_dirs = [
            PROJECT_ROOT / "allure-results",
            PROJECT_ROOT / "configurable" / "allure-results",
            PROJECT_ROOT / "report" / "allure-results",
            PROJECT_ROOT / "workflow" / "allure-results",
        ]
        cutoff = (job.started_ts or time.time()) - 2.0
        copied = 0

        for src_dir in candidate_dirs:
            if not src_dir.exists():
                continue
            for item in src_dir.iterdir():
                if item.is_file() and item.stat().st_mtime >= cutoff:
                    shutil.copy2(item, temp_results / item.name)
                    copied += 1

        if copied == 0:
            shutil.rmtree(temp_results, ignore_errors=True)
            return None

        out_dir = REPORTS_DIR / job.job_id
        try:
            proc = subprocess.run(
                ["allure", "generate", str(temp_results), "-o", str(out_dir), "--clean"],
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
        finally:
            shutil.rmtree(temp_results, ignore_errors=True)
        return None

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
            job.append_log(f"=== Starting Job {job.job_id} | Suite: {job.suite} | Mode: {job.mode} ===")

            env = os.environ.copy()
            env["PYTHONUNBUFFERED"] = "1"
            existing_pp = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = f"{PROJECT_ROOT}:{existing_pp}" if existing_pp else str(PROJECT_ROOT)

            overall_rc = 0
            try:
                commands = self._build_commands(job)
                if not commands:
                    job.append_log("[ERROR] No matching test scripts found to execute.")
                    overall_rc = 1

                for idx, (cmd, cwd) in enumerate(commands, start=1):
                    if job.cancel_requested:
                        break
                    job.append_log(f"\n[{idx}/{len(commands)}] Running: {' '.join(cmd)}")
                    proc = subprocess.Popen(
                        cmd,
                        cwd=str(cwd),
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL,
                        text=True,
                        bufsize=1,
                        start_new_session=True,
                    )
                    job.process = proc

                    assert proc.stdout is not None
                    for line in proc.stdout:
                        job.append_log(line)

                    rc = proc.wait()
                    job.process = None
                    job.append_log(f"[{idx}/{len(commands)}] Exit code: {rc}")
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

                job.report_url = self._generate_allure_report(job)
                job.append_log(f"=== Finished Job {job.job_id} | Status: {job.status.upper()} ===")
                self.pending_queue.task_done()


manager = JobManager()
app = FastAPI(title="Robo2mation Web Runner")
app.mount("/reports", StaticFiles(directory=str(REPORTS_DIR), html=True), name="reports")


class RunJobRequest(BaseModel):
    suite: str
    mode: str = "tests"  # "tests" or "suite"
    tests: List[str] = []
    extra_args: List[str] = []


@app.get("/api/suites", dependencies=[Depends(verify_auth)])
def api_suites():
    return {"suites": discover_suites()}


@app.post("/api/jobs", dependencies=[Depends(verify_auth)])
def api_create_job(payload: RunJobRequest):
    if payload.suite not in SUITE_CONFIG:
        raise HTTPException(status_code=400, detail="Unknown suite")
    if payload.mode not in ("tests", "suite"):
        raise HTTPException(status_code=400, detail="Invalid mode")
    if payload.mode == "tests" and not payload.tests:
        raise HTTPException(status_code=400, detail="Select at least one test case")
    job = manager.enqueue(payload.suite, payload.mode, payload.tests, payload.extra_args)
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
    return {"ok": True}


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Robo2mation Web Runner</title>
  <style>
    :root {
      --bg: #0f172a;
      --panel: #1e293b;
      --border: #334155;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --green: #22c55e;
      --red: #ef4444;
      --amber: #f59e0b;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
    }
    header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 12px 20px;
      background: var(--panel);
      border-bottom: 1px solid var(--border);
    }
    header h1 { margin: 0; font-size: 18px; letter-spacing: 0.3px; }
    header span { font-size: 12px; color: var(--muted); }
    .layout {
      display: grid;
      grid-template-columns: 360px 1fr;
      gap: 14px;
      padding: 14px;
      height: calc(100vh - 54px);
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
      padding: 10px 14px;
      border-bottom: 1px solid var(--border);
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      font-weight: 600;
      font-size: 14px;
    }
    .tabs {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      border-bottom: 1px solid var(--border);
    }
    .tab {
      background: transparent;
      color: var(--muted);
      border: none;
      padding: 9px 4px;
      cursor: pointer;
      font-size: 12px;
      font-weight: 600;
      border-bottom: 2px solid transparent;
    }
    .tab.active { color: var(--accent); border-bottom-color: var(--accent); }
    .controls {
      padding: 10px 12px;
      display: flex;
      flex-direction: column;
      gap: 8px;
      border-bottom: 1px solid var(--border);
    }
    input[type="text"] {
      width: 100%;
      padding: 7px 10px;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: var(--bg);
      color: var(--text);
      font-size: 13px;
    }
    .btn-row { display: flex; gap: 6px; flex-wrap: wrap; }
    button {
      padding: 7px 11px;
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
    iframe#vncFrame {
      width: 100%;
      height: 100%;
      min-height: 360px;
      border: none;
      background: #000;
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
    <h1>Robo2mation Live Web Runner</h1>
    <span>Cross-OS Browser Execution • No Local Install Required</span>
  </header>

  <div class="layout">
    <!-- Left Column: Suite & Test Selector + Job Queue -->
    <div class="card">
      <div class="tabs" id="suiteTabs"></div>
      <div class="controls">
        <input type="text" id="searchBox" placeholder="Filter tests (e.g. tc009, rep017, wf185)..." />
        <div class="btn-row">
          <button onclick="selectAllVisible()">Select Visible</button>
          <button onclick="clearSelection()">Clear</button>
          <button class="primary" onclick="runSelected()">Run Selected</button>
          <button class="success" onclick="runFullSuite()">Run Full Suite</button>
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
          <span>Live Browser Execution (noVNC)</span>
          <div class="btn-row">
            <button onclick="reloadVnc()">Reconnect View</button>
            <button onclick="fullscreenVnc()">Fullscreen</button>
          </div>
        </div>
        <iframe id="vncFrame" src="/vnc/?autoconnect=1&resize=scale&path=vnc/websockify"></iframe>
      </div>

      <div class="card">
        <div class="card-header">
          <span id="activeJobTitle">Console Output</span>
          <div class="btn-row">
            <a id="reportLink" class="report-link" href="#" target="_blank" style="display:none;">Open Allure Report ↗</a>
            <button id="stopBtn" class="danger" onclick="stopActiveJob()" style="display:none;">Stop Run</button>
          </div>
        </div>
        <pre id="logBox">Select test cases on the left and click "Run Selected" or "Run Full Suite".</pre>
      </div>
    </div>
  </div>

  <script>
    let suites = {};
    let currentSuite = "dms";
    let selectedTests = {};
    let activeJobId = null;
    let logOffset = 0;

    async function loadSuites() {
      const res = await fetch("/api/suites");
      const data = await res.json();
      suites = data.suites;
      for (const k of Object.keys(suites)) selectedTests[k] = new Set();
      renderTabs();
      renderTestList();
    }

    function renderTabs() {
      const el = document.getElementById("suiteTabs");
      el.innerHTML = "";
      for (const key of ["dms", "configurable", "report", "workflow"]) {
        const s = suites[key];
        if (!s) continue;
        const btn = document.createElement("button");
        btn.className = "tab" + (key === currentSuite ? " active" : "");
        btn.textContent = `${s.label} (${s.tests.length})`;
        btn.onclick = () => { currentSuite = key; renderTabs(); renderTestList(); };
        el.appendChild(btn);
      }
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
        const span = document.createElement("span");
        span.textContent = name;
        label.appendChild(cb);
        label.appendChild(span);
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
      const res = await fetch("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ suite: currentSuite, mode, tests })
      });
      if (!res.ok) {
        const err = await res.json();
        alert(err.detail || "Failed to queue job");
        return;
      }
      const job = await res.json();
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
        const desc = j.mode === "suite" ? `${j.suite} (full suite)` : `${j.suite} (${j.tests.length} tests)`;
        const qInfo = j.queue_position ? ` #${j.queue_position}` : "";
        row.innerHTML = `
          <div>
            <strong>${desc}</strong>
            <div style="color:var(--muted);font-size:11px;">${j.job_id} • ${j.created_at}${j.duration_sec !== null ? ` • ${j.duration_sec}s` : ""}</div>
          </div>
          <span class="badge ${j.status}">${j.status}${qInfo}</span>
        `;
        el.appendChild(row);
      }
    }

    async function pollActiveJob() {
      if (!activeJobId) return;
      const res = await fetch(`/api/jobs/${activeJobId}?offset=${logOffset}`);
      if (!res.ok) return;
      const job = await res.json();

      document.getElementById("activeJobTitle").textContent =
        `Job ${job.job_id} (${job.suite} • ${job.status.toUpperCase()})`;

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
      const f = document.getElementById("vncFrame");
      f.src = "/vnc/?autoconnect=1&resize=scale&path=vnc/websockify&t=" + Date.now();
    }

    function fullscreenVnc() {
      const f = document.getElementById("vncFrame");
      if (f.requestFullscreen) f.requestFullscreen();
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


@app.get("/", response_class=HTMLResponse, dependencies=[Depends(verify_auth)])
def index(_request: Request):
    return DASHBOARD_HTML