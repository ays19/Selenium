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

An end-to-end Python and Selenium 4 test automation framework for **Robo2mation Enterprise Content Management (ECM v6)** covering **276 automated test cases** across 4 suites (**DMS**, **Report**, **Configurable**, **Workflow**) — built strictly **without `pytest`**, using Page Object Model (POM), persistent Chrome workers with cookie/session reuse, Atomic-JS DOM queries, and single-pass batched Excel + Allure 2 reporting across all **3 execution modes** (Terminal CLI, Desktop GUI / `.exe`, and FastAPI Web Runner / Docker).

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
```powershell
python run_all.py --headless --workers 2
python report/run_all.py --headless --workers 2
python configurable/run_all.py --skip-sso --headless
python workflow/run_all.py --headless --workers 2
```

### 2. Desktop GUI & Standalone Windows Executable (`Robo2mation_Runner.exe`)
```powershell
python app_gui.py
python build_exe.py
```

### 3. Live Web Runner (Localhost, Docker, or Hugging Face Spaces)
```powershell
# Local Windows
pip install -r requirements-web.txt
uvicorn web_runner.web_app:app --host 0.0.0.0 --port 8000

# Docker Compose (multi-container with noVNC)
docker compose up --build
```

For **Hugging Face Spaces (Docker SDK, free 16 GB RAM)**, push this repository to a **Private** Docker Space and configure your `.env` keys (plus `WEB_USERNAME` and `WEB_PASSWORD`) under **Settings → Variables and secrets**.
