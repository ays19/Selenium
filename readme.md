---
title: Robo2mation Web Runner
emoji: 🚀
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
---

# Robo2mation ECM v6 – Selenium Test Automation Framework

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Selenium](https://img.shields.io/badge/Selenium-4-43B02A?logo=selenium&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Web%20Runner-009688?logo=fastapi&logoColor=white)
![Allure](https://img.shields.io/badge/Reports-Allure%20%2B%20Excel-orange)
![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?logo=docker&logoColor=white)
![Tests](https://img.shields.io/badge/Automated%20Tests-276-blueviolet)

An end-to-end UI test automation framework for the **Robo2mation Enterprise Content Management (ECM v6)** web application, built with **Python and Selenium 4**.

It automates **276 real-world test cases** across four modules (Document Management, Reports, Configuration, and Workflow) and can be run from the **terminal, a desktop app, or a web dashboard**.

---

## Highlights

| What | Why it matters |
|---|---|
| **Page Object Model (POM)** | Locators and page actions live in `pages/`, so UI changes are fixed in one place instead of every test. |
| **No test-runner lock-in** | Custom lightweight runner (no `pytest`). Each test is a plain script you can run on its own. |
| **Session reuse** | Logged-in Chrome sessions and cookies are shared between tests, cutting repeated login time. |
| **Safe parallel execution** | `--workers N` runs tests in parallel; tests that switch users or share data run in a separate serial lane. |
| **Stable on dynamic UIs** | Explicit waits plus single-call JavaScript DOM reads reduce flaky “stale element” failures on tables and grids. |
| **Dual reporting** | Results are written back to the team's Excel test sheet and to Allure HTML reports with screenshots. |
| **Three ways to run** | CLI, Tkinter desktop GUI (packaged as a Windows `.exe`), or FastAPI web dashboard with live browser view, deployable via Docker. |

**Tech stack:** Python · Selenium 4 · FastAPI · Uvicorn · Tkinter · openpyxl · Allure · PyInstaller · Docker · Nginx · noVNC

---

## Test Coverage

| Suite | Tests | Example scenarios |
|---|---:|---|
| **DMS** (Document Management) | 85 | Upload, versioning, check-out, archive/restore, sharing, watermarks, metadata, bulk upload, master tables, search, Maker-Checker review, OCR, chat with PDF |
| **Report** | 101 | Role-based visibility, search, filters, date ranges, sorting, CSV exports |
| **Configurable** | 29 | User Maker-Checker lifecycle, role access, approvals/rejections, account lockout, Microsoft SSO |
| **Workflow** | 61 | Inbox, Drafts, Participated, Unclaimed, Overdue, Reassign, Delegation, Global Search, email notifications (IMAP/Outlook) |

---

## How It Works

```mermaid
flowchart LR
    A["Runner<br/>CLI / GUI / Web"] --> B["Test script<br/>tc*, rep*, con*, wf*"]
    B --> C["Page Objects<br/>pages/"]
    C --> D["Selenium + Chrome"]
    D --> E["ECM v6 App"]
    B --> F["Results"]
    F --> G["Excel sheet"]
    F --> H["Allure report"]
    F --> I["Logs + screenshots"]
```

1. A **runner** (`run_all.py`, desktop GUI, or web dashboard) picks the tests to run.
2. Each **test script** describes *what* to check, using reusable **page objects** that know *how* to interact with the UI.
3. **Results** are collected and saved to Excel, Allure, and log files.

---

## Project Structure

```text
robo2_test_cases/
├── login/                 # Basic valid/invalid login examples
└── dms/                   # Main framework (run all commands from here)
    ├── pages/             # Page Objects (base page, login, upload, explorer, review, ...)
    ├── core/              # Shared admin modules (users, roles, groups, departments, ...)
    ├── tc*.py             # 85 DMS tests
    ├── report/            # 101 Report tests  + run_all.py
    ├── configurable/      # 29 Configurable tests + run_all.py
    ├── workflow/          # 61 Workflow tests + run_all.py
    ├── run_all.py         # Parallel runner for the DMS suite
    ├── common.py          # Shared test session and scenario helpers
    ├── app_gui.py         # Desktop GUI runner
    ├── build_exe.py       # Builds the standalone Windows .exe
    ├── web_runner/        # FastAPI web dashboard
    ├── allure_reporter.py # Allure result writer
    ├── Dockerfile         # Single-container image (Chromium + Xvfb + Allure)
    ├── docker-compose.yml # Selenium + noVNC + FastAPI + Nginx stack
    ├── .env.example       # Configuration template
    └── requirements-web.txt
```

---

## Getting Started

**Prerequisites:** Python 3.11+, Google Chrome. *(Optional: Java for the Allure CLI, Docker for containers.)*

```powershell
git clone <repo-url>
cd robo2_test_cases/dms
python -m venv ..\.venv
..\.venv\Scripts\Activate.ps1
pip install -r requirements-web.txt
copy .env.example .env
```

Open `.env` and fill in at least:

| Variable | Purpose |
|---|---|
| `BASE_URL` | URL of the ECM application under test |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | Admin account |
| `GENERAL_USERNAME` / `GENERAL_PASSWORD` | Regular user account |
| `EXCEL_PATH` | Test case workbook for result updates (keep it closed during runs) |

Other variables are suite-specific and documented inline in `.env.example`.

---

## Running Tests

All commands run from `robo2_test_cases/dms/`.

```powershell
# Run a single test
python tc051_my_documents.py

# Run a full suite
python run_all.py --headless --workers 2            # DMS
python report/run_all.py --headless --workers 2     # Report
python configurable/run_all.py --headless --skip-sso
python workflow/run_all.py --headless --workers 2

# Run selected tests only, without updating Excel
python run_all.py tc014 tc022 --no-excel
```

| Flag | Effect |
|---|---|
| `--headless` | Run Chrome without a visible window |
| `--workers N` | Number of parallel browser workers |
| `--no-excel` | Skip writing results to the Excel workbook |
| `--fresh-browser` | New Chrome session per test (Report, Configurable, Workflow; DMS uses `--isolated`) |
| `--skip-sso` | Skip Microsoft SSO tests (Configurable) |

**Other ways to run:**

```powershell
python app_gui.py                                          # Desktop GUI
python build_exe.py                                        # Build dist/Robo2mation_Runner.exe
uvicorn web_runner.web_app:app --host 0.0.0.0 --port 8000  # Web dashboard
docker compose up --build                                  # Full Docker stack
```

> **Hugging Face Spaces:** this repo can be deployed as a private Docker Space. Add your `.env` values plus `WEB_USERNAME` / `WEB_PASSWORD` under *Settings → Variables and secrets*.

---

## Reports & Debugging

- **Excel:** pass / fail / blocked results are written to the workbook in one batch at the end of a run.
- **Allure:** view with `allure serve allure-results`, or open it with one click from the desktop GUI.
- **Logs & screenshots:** failed tests save output to `logs/<test>.log` and images to `screenshots/`. Logs for passing tests are removed automatically.

---

## Adding a New Test (for learners)

Every test follows the same small pattern; see [`tc051_my_documents.py`](robo2_test_cases/dms/tc051_my_documents.py):

```python
import common as c

TEST_CASE_ID = "DMS-TC051"

def permitted_only(session: c.DmsSession) -> tuple[bool, str]:
    ok = session.explorer.explorer_has_tree_path("/Some/DocType/")
    return ok, "Doc-type visible" if ok else "Doc-type missing"

SCENARIOS = [("Permitted doc-types only", permitted_only)]

if __name__ == "__main__":
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)
```

1. Write one function per scenario that returns `(passed, message)`.
2. Use page objects from `session` (e.g. `session.explorer`) instead of raw Selenium calls.
3. If a new UI action is needed, add it as a method in the matching file under `pages/`.
4. Name the file `tcXXX_short_description.py` so `run_all.py` picks it up automatically.
