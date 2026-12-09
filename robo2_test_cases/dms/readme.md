---
title: Robo2mation Web Runner
emoji: 🚀
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
---

# Robo2mation V6.0 Selenium Test Automation Suite

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Selenium](https://img.shields.io/badge/Selenium-4-43B02A?logo=selenium&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Web%20Runner-009688?logo=fastapi&logoColor=white)
![Allure](https://img.shields.io/badge/Reporting-Allure%202%20%2B%20Excel-orange)
![Docker](https://img.shields.io/badge/Docker-noVNC%20%7C%20HF%20Spaces-2496ED?logo=docker&logoColor=white)
![Tests](https://img.shields.io/badge/Automated%20Tests-276-blueviolet)

An end-to-end Python and Selenium 4 test automation framework for **Robo2mation Enterprise Content Management (ECM v6)** covering **276 automated test cases** across 4 suites (**DMS**, **Report**, **Configurable**, and **Workflow**). Built without `pytest`, it combines a Page Object Model (POM) architecture, persistent Chrome workers with cookie reuse, safe parallel execution, batched Excel + Allure 2 reporting, and three execution modes (CLI, Desktop GUI / `.exe`, and FastAPI Web Runner / Docker).

---

## Architecture & Key Features

- **Page Object Model (POM) without `pytest`**: Separates selectors and page actions (`pages/`) from standalone test scripts so tests run individually or in batches with zero external test-runner lock-in.
- **Persistent Browser & Session Reuse**: Shares authenticated Chrome workers and cookies across tests to eliminate repetitive login overhead.
- **Safe Parallel Execution**: Multi-worker pool (`--workers N`) with an automatic serial lane for account-switching and shared-state tests.
- **Atomic-JS DOM Queries**: Minimizes stale-element flakiness and WebDriver round-trip latency on dynamic tables and grids.
- **Dual Reporting**: Single-pass batched Excel result updates (`openpyxl`) alongside Allure 2 HTML reports with screenshots and failure logs.
- **Multi-Mode Execution**: Run via Terminal CLI, High-DPI Tkinter Desktop GUI (or PyInstaller `.exe`), or FastAPI Web Runner with live screen streaming and Docker/noVNC.

---

## Test Coverage (276 Automated Tests)

| Suite | Location / Pattern | Count | Key Scenarios Covered |
|---|---|---:|---|
| **DMS** | `tc002_*.py` .. `tc139_*.py` | 85 | Upload, 18-file attach, PDF merge, metadata, versioning, checkout, archive/trash, sharing, watermarks, Explorer, categorization, bulk upload, master tables, search, Maker-Checker, OCR, Ask Effy AI |
| **Report** | `report/rep001_*.py` .. `rep102_*.py` | 101 | Role visibility (`own`, `all`, dept/process, `denied`), search, filters, date ranges, sorting, direct and queued `.csv` exports across Core, DMS, and Workflow reports |
| **Configurable** | `configurable/con001_*.py` .. `con029_*.py` | 29 | User Maker/Checker lifecycle, role access, approvals/rejections, table controls, account lockout, Microsoft SSO login |
| **Workflow** | `workflow/wf185_*.py` .. `wf247_*.py` | 61 | System & IMAP/Outlook notifications, Inbox, Participated, Drafts, At Risk, Overdue, Unclaimed, Reassign, Delegation, Global Search |

---

## Project Structure

```text
dms/
├── pages/                # Page Object Model classes (login, upload, explorer, master table, review)
├── core/                 # Shared helpers and core management modules
├── tc*.py & run_all.py   # 85 DMS tests and the primary parallel runner
├── report/               # 101 Report tests (rep*.py) + suite run_all.py
├── configurable/         # 29 Configurable tests (con*.py) + suite run_all.py
├── workflow/             # 61 Workflow tests (wf*.py) + suite run_all.py
├── app_gui.py            # High-DPI Tkinter desktop runner
├── build_exe.py          # PyInstaller builder for standalone Robo2mation_Runner.exe
├── web_runner/           # FastAPI dashboard & live browser screen streaming
├── allure_reporter.py    # Allure 2 result emitter (with allure_viewer.py local viewer)
├── Dockerfile            # Single-container web runner image (Chromium + Xvfb + Allure)
├── docker-compose.yml    # Multi-container stack (Selenium + noVNC + FastAPI + Nginx)
├── .env.example          # Environment, credential, and suite configuration template
└── requirements-web.txt  # Python dependencies for CLI, GUI, and Web Runner
```

---

## Quick Start

**Prerequisites:** Python 3.11+ and Google Chrome / Chromium (optional: Java for Allure CLI; Docker for containerized runs).

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-web.txt
copy .env.example .env
```

Edit `.env` with your `BASE_URL`, `ADMIN_USERNAME`/`ADMIN_PASSWORD`, `GENERAL_USERNAME`/`GENERAL_PASSWORD`, and `EXCEL_PATH`. Keep the Excel workbook closed while tests run (or pass `--no-excel`).

---

## Execution Modes

### 1. Terminal CLI Runners
```powershell
# Run full suites in parallel headless mode
python run_all.py --headless --workers 2
python report/run_all.py --headless --workers 2
python configurable/run_all.py --skip-sso --headless
python workflow/run_all.py --headless --workers 2

# Targeted runs or fast dev runs without Excel updates
python run_all.py tc014 tc022
python run_all.py --no-excel --headless
```

### 2. Desktop GUI & Standalone Windows `.exe`
```powershell
python app_gui.py     # Launch the Tkinter desktop client
python build_exe.py   # Package standalone dist/Robo2mation_Runner.exe
```

### 3. Web Runner, Docker & Cloud
```powershell
# Local FastAPI dashboard
uvicorn web_runner.web_app:app --host 0.0.0.0 --port 8000

# Multi-container Docker Compose (Selenium + noVNC + FastAPI + Nginx)
docker compose up --build
```

For **Hugging Face Spaces (Docker SDK, 16 GB RAM)**, push this directory to a **Private** Docker Space and set your `.env` keys (plus `WEB_USERNAME` and `WEB_PASSWORD`) under **Settings -> Variables and secrets**.

---

## Reports & Debugging

- **Excel Workbook**: Batched pass/fail/blocked updates are written once at the end of each run (skip with `--no-excel`).
- **Allure 2 Reports**: Results are saved to `allure-results/`; inspect them with `allure serve allure-results` or the built-in `allure_viewer.py`.
- **Failure Logs & Screenshots**: Failing, blocked, or timed-out test output is stored in `logs/<test>.log` (auto-removed on pass) with screenshots in `screenshots/`.
