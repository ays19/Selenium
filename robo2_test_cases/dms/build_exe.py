"""
Automated PyInstaller build script for Robo2mation Test Runner (DMS, Report, Configurable, Workflow).
Run with: python build_exe.py
"""

import importlib.util
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent

IGNORE_PATTERNS = shutil.ignore_patterns(
    "__pycache__",
    "*.pyc",
    "*.pyo",
    "logs",
    ".chrome_ms_sso_profile",
    "downloads",
    "screenshots",
    "allure-results",
    "WorkflowVenv",
    "results",
    ".cph",
    ".vscode",
)

ROOT_RUNTIME_FILES = (
    "common.py",
    "env_config.py",
    "dms_config.py",
    "allure_reporter.py",
    "allure_viewer.py",
    "gui_worker.py",
    "run_all.py",
)

SUBMODULE_DIRS = ("pages", "core", "report", "configurable", "workflow")


def kill_old_processes():
    """Kill any running instances of the app or chromedriver so files aren't locked."""
    print("[*] Checking for running instances...", flush=True)
    for proc in ["Robo2mation_Runner.exe", "chromedriver.exe"]:
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", proc, "/T"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
        except Exception:
            pass
    time.sleep(0.5)


def _remove_readonly(func, path, excinfo):
    """Clear read-only bit and retry removal on Windows."""
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except Exception:
        pass


def ensure_unlocked_dist(dist_dir: Path):
    """Ensure the dist directory can be cleaned before PyInstaller runs."""
    excel_in_dist = (
        dist_dir
        / "Robo2mation_Runner"
        / "Robo2mation_26Q1_Sanity_Test_Case_Doc.xlsx"
    )
    if excel_in_dist.exists():
        try:
            with open(excel_in_dist, "ab"):
                pass
        except PermissionError:
            print(
                "\n[!] WARNING: 'Robo2mation_26Q1_Sanity_Test_Case_Doc.xlsx' is open in Excel or locked!",
                flush=True,
            )
            if sys.stdin and sys.stdin.isatty():
                try:
                    input(
                        "    -> Please save & close Excel now, then press ENTER to continue..."
                    )
                except EOFError:
                    pass


REQUIRED_PACKAGES = (
    "selenium",
    "openpyxl",
    "dotenv",
    "allure_commons",
    "pluggy",
    "attrs",
    "pytest",
)


def _reexec_in_venv_if_needed() -> None:
    """Re-launch using the project .venv Python if required packages are missing here."""
    missing = [pkg for pkg in REQUIRED_PACKAGES if importlib.util.find_spec(pkg) is None]
    if not missing or os.environ.get("ROBO2_BUILD_REEXEC") == "1":
        return

    current_exe = os.path.normcase(os.path.abspath(sys.executable))
    candidates = (
        ROOT / ".venv" / "Scripts" / "python.exe",
        ROOT.parent / ".venv" / "Scripts" / "python.exe",
        ROOT.parent.parent / ".venv" / "Scripts" / "python.exe",
    )
    for candidate in candidates:
        if not candidate.exists():
            continue
        candidate_exe = os.path.normcase(os.path.abspath(str(candidate)))
        if candidate_exe == current_exe:
            continue
        print(f"[*] Switching to project virtual environment: {candidate}", flush=True)
        env = {**os.environ, "ROBO2_BUILD_REEXEC": "1"}
        rc = subprocess.call(
            [str(candidate), "-u", str(Path(__file__).resolve()), *sys.argv[1:]],
            env=env,
        )
        raise SystemExit(rc)


def _verify_required_packages() -> None:
    """Fail fast if build_exe.py is invoked outside the venv where dependencies live."""
    missing = [pkg for pkg in REQUIRED_PACKAGES if importlib.util.find_spec(pkg) is None]
    if missing:
        print(
            "[!] ERROR: Missing required runtime package(s) in this Python environment: "
            + ", ".join(missing)
        )
        print(f"    Current interpreter: {sys.executable}")
        print(
            "    Run this build script from the project virtual environment (.venv) or install: "
            + " ".join(missing)
        )
        raise SystemExit(1)


def _stage_clean_submodules(stage_root: Path) -> list[tuple[Path, str]]:
    """Copy submodule folders into build/_stage stripped of __pycache__, logs, and Chrome profiles."""
    staged: list[tuple[Path, str]] = []
    stage_root.mkdir(parents=True, exist_ok=True)
    for name in SUBMODULE_DIRS:
        src = ROOT / name
        if src.is_dir():
            dst = stage_root / name
            shutil.copytree(src, dst, ignore=IGNORE_PATTERNS, dirs_exist_ok=True)
            staged.append((dst, name))
    return staged


def build():
    _reexec_in_venv_if_needed()
    _verify_required_packages()
    kill_old_processes()

    if importlib.util.find_spec("PyInstaller") is None:
        print("[*] Installing PyInstaller...")
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "--upgrade", "pyinstaller"]
        )
    else:
        print("[*] PyInstaller verified.")

    dist_dir = ROOT / "dist"
    build_dir = ROOT / "build"

    ensure_unlocked_dist(dist_dir)

    for d in [dist_dir, build_dir]:
        if d.exists():
            try:
                shutil.rmtree(d, onexc=_remove_readonly)
            except TypeError:
                shutil.rmtree(d, onerror=_remove_readonly)
            except Exception as e:
                print(f"[!] Warning: Could not remove {d.name} automatically ({e}).")

    print("[*] Staging clean module directories (excluding caches, logs, and browser profiles)...")
    stage_root = build_dir / "_stage"
    staged_dirs = _stage_clean_submodules(stage_root)

    print("[*] Compiling Test Automation Suite into Executable...")

    pyinstaller_cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onedir",
        "--windowed",
        "--name=Robo2mation_Runner",
        "--collect-all=selenium",
        "--collect-all=openpyxl",
        "--collect-all=dotenv",
        "--collect-all=allure_commons",
        "--collect-all=pluggy",
        "--collect-all=attrs",
        "--collect-all=pytest",
        "--collect-all=_pytest",
        "--collect-all=allure_pytest",
        "--hidden-import=allure_commons",
        "--hidden-import=allure_commons.types",
        "--hidden-import=allure_commons.lifecycle",
        "--hidden-import=allure_commons.logger",
        "--hidden-import=allure_commons.model2",
        "--hidden-import=allure_commons.utils",
        "--hidden-import=pluggy",
        "--hidden-import=attr",
        "--hidden-import=attrs",
        "--hidden-import=allure_viewer",
        "--hidden-import=gui_worker",
        "--hidden-import=env_config",
        "--hidden-import=dms_config",
        "--hidden-import=imaplib",
        "--hidden-import=ssl",
        "--hidden-import=csv",
        "--hidden-import=zipfile",
        "--hidden-import=ast",
        "--hidden-import=base64",
        "--hidden-import=queue",
        "--hidden-import=email",
        "--hidden-import=email.header",
        "--hidden-import=email.message",
        "--hidden-import=email.parser",
        "--hidden-import=email.policy",
        "--hidden-import=email.utils",
        "--hidden-import=email.mime",
        "--hidden-import=email.mime.text",
        "--hidden-import=email.mime.multipart",
        "--exclude-module=core",
        "--exclude-module=workflow",
        "--exclude-module=report",
        "--exclude-module=configurable",
    ]

    for fname in ROOT_RUNTIME_FILES:
        fpath = ROOT / fname
        if fpath.is_file():
            pyinstaller_cmd.append(f"--add-data={fpath}{os.pathsep}.")

    for tc_file in sorted(ROOT.glob("tc*.py")):
        pyinstaller_cmd.append(f"--add-data={tc_file}{os.pathsep}.")

    for staged_path, dest_name in staged_dirs:
        pyinstaller_cmd.append(f"--add-data={staged_path}{os.pathsep}{dest_name}")

    assets_dir = ROOT / "assets"
    if assets_dir.exists():
        pyinstaller_cmd.append(f"--add-data={assets_dir}{os.pathsep}assets")
        icon = assets_dir / "app.ico"
        if icon.exists():
            pyinstaller_cmd.append(f"--icon={icon}")

    pyinstaller_cmd.append(str(ROOT / "app_gui.py"))
    subprocess.check_call(pyinstaller_cmd, cwd=str(ROOT))

    target_folder = dist_dir / "Robo2mation_Runner"

    print("[*] Copying runtime files into distribution folder...")
    for script_file in list(sorted(ROOT.glob("tc*.py"))) + [ROOT / f for f in ROOT_RUNTIME_FILES]:
        if script_file.is_file():
            shutil.copy2(script_file, target_folder / script_file.name)

    for staged_path, dest_name in staged_dirs:
        shutil.copytree(staged_path, target_folder / dest_name, dirs_exist_ok=True)

    for asset in [".env", "Robo2mation_26Q1_Sanity_Test_Case_Doc.xlsx"]:
        src = ROOT / asset if (ROOT / asset).exists() else (ROOT.parent / asset)
        if src.exists():
            try:
                shutil.copy2(src, target_folder / asset)
            except PermissionError:
                print(f"[!] Skipped overwriting locked file: {asset}")

    if assets_dir.exists():
        shutil.copytree(assets_dir, target_folder / "assets", dirs_exist_ok=True)

    test_files_src = ROOT / "test_files"
    if test_files_src.exists():
        shutil.copytree(test_files_src, target_folder / "test_files", dirs_exist_ok=True)

    print("\n" + "=" * 60)
    print(" BUILD SUCCESSFUL!")
    print(f" Executable Folder: {target_folder.resolve()}")
    print("=" * 60)


if __name__ == "__main__":
    build()
