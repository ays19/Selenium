# Robo2mation V6.0 Selenium Test Automation Suite

An end-to-end Python and Selenium 4 test automation framework for **Robo2mation Enterprise Content Management (ECM v6)** covering **276 automated test cases** across 4 suites (**DMS**, **Report**, **Configurable**, **Workflow**) — built strictly **without `pytest`**, using Page Object Model (POM), persistent Chrome workers with cookie/session reuse, Atomic-JS DOM queries, and single-pass batched Excel + Allure 2 reporting across all **3 execution modes** (Terminal CLI, Desktop GUI / `.exe`, and FastAPI Web Runner / Docker noVNC).

---

## Test Suites (276 Tests)

| Suite | Prefix / Folder | Count | Coverage |
|---|---|---:|---|
| **DMS** | `tc002_*.py` .. `tc139_*.py` (root) | 85 | Upload, attach (18 file types), PDF merge, metadata, versioning, checkout, archive/trash, sharing, watermarks, Explorer, categorization, bulk upload, master table, search, Maker-Checker, OCR, Ask Effy AI |
| **Report** | `report/rep001_*.py` .. `rep102_*.py` | 101 | Role visibility (`own`, `all`, dept/process, `denied`), search, filters, date ranges, sorting, direct/queued `.csv` exports across Core, DMS, and Workflow reports |
| **Configurable** | `configurable/con001_*.py` .. `con029_*.py` | 29 | User Maker/Checker workflows, role access, approval/rejection lifecycle, table controls, lockout, and SSO login |
| **Workflow** | `workflow/wf185_*.py` .. `wf247_*.py` | 61 | Case notifications (system & IMAP email), Inbox, Participated, Saved/Drafts, At Risk, Monitoring, Unclaimed, Reassign, Delegation, Global Search |

---

## 3 Execution Modes (All Fast Persistent-Browser + Cookie Reuse)

### 1. Terminal CLI Runners
Each suite provides a high-speed `run_all.py` runner supporting persistent Chrome, role grouping, parallel workers (`--workers N`), headless mode (`--headless`), and single-pass batched Excel saving:

```powershell
# DMS
python run_all.py --headless --workers 2

# Report
python report/run_all.py --headless --workers 2

# Configurable
python configurable/run_all.py --skip-sso --headless

# Workflow
python workflow/run_all.py --headless --workers 2
```

### 2. Desktop GUI & Standalone Windows Executable (`Robo2mation_Runner.exe`)
Run the High-DPI Tkinter GUI directly or build/run the compiled `.exe`:

```powershell
# Run GUI from source
python app_gui.py

# Build standalone EXE into dist/Robo2mation_Runner/Robo2mation_Runner.exe
python build_exe.py
```

The GUI spawns [gui_worker.py](gui_worker.py) once per selected module (`--worker-module`), streaming live `__GUI_EVT__:<json>` progress events into the table, console, and charts while reusing 1 Chrome per worker and saving Excel once at the end.

### 3. Live Web Runner (Localhost or Docker + noVNC)
[web_runner/web_app.py](web_runner/web_app.py) serves a FastAPI live dashboard (`Run Selected`, `Run Full Suite`, `Run All Suites`, live browser screen stream / noVNC iframe, Allure HTML report link) that also groups selected tests by suite and invokes [gui_worker.py](gui_worker.py) **once per module** so Chrome stays open and reuses sessions across tests:

```powershell
# Local Windows Web Runner
pip install -r requirements-web.txt
uvicorn web_runner.web_app:app --host localhost --port 8000

# Docker Compose (FastAPI + Selenium Standalone Chromium + Nginx/noVNC)
docker compose up --build
```
