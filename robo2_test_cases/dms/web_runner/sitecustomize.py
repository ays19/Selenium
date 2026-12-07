import os
import sys

_REMOTE_URL = os.environ.get("SELENIUM_REMOTE_URL", "").strip()
_CHROME_BIN = os.environ.get("CHROME_BIN", "").strip()
_CHROMEDRIVER_PATH = os.environ.get("CHROMEDRIVER_PATH", "").strip()

if _REMOTE_URL:
    try:
        import selenium.webdriver as _wd
        import selenium.webdriver.chrome.webdriver as _chrome_wd
        from selenium.webdriver.chrome.options import Options as _ChromeOptions
        from selenium.webdriver.remote.file_detector import LocalFileDetector

        _OrigRemote = _wd.Remote

        class _RemoteLiveChrome(_OrigRemote):
            """Drop-in replacement for webdriver.Chrome inside Docker Compose live-view mode."""

            def __init__(self, options=None, service=None, keep_alive=True, *args, **kwargs):
                opts = options if options is not None else _ChromeOptions()

                try:
                    opts.binary_location = ""
                except Exception:
                    pass

                # Strip headless and local profile flags so the browser renders live in noVNC
                cleaned_args = [
                    arg
                    for arg in getattr(opts, "_arguments", [])
                    if not arg.startswith("--headless")
                    and not arg.startswith("--user-data-dir")
                ]
                opts._arguments = cleaned_args

                for flag in (
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                    "--window-size=1920,1080",
                    "--start-maximized",
                ):
                    if flag not in opts._arguments:
                        opts.add_argument(flag)

                shared_dl = os.environ.get("SELENIUM_SHARED_DOWNLOADS", "/shared/downloads")
                exp_opts = getattr(opts, "_experimental_options", {})
                prefs = dict(exp_opts.get("prefs", {}))
                prefs["download.default_directory"] = shared_dl
                prefs.setdefault("download.prompt_for_download", False)
                prefs.setdefault("download.directory_upgrade", True)
                prefs["profile.default_content_setting_values.automatic_downloads"] = 1
                prefs["safebrowsing.enabled"] = False
                opts.add_experimental_option("prefs", prefs)

                super().__init__(
                    command_executor=_REMOTE_URL,
                    options=opts,
                    keep_alive=keep_alive,
                )
                self.file_detector = LocalFileDetector()

        _wd.Chrome = _RemoteLiveChrome
        _chrome_wd.WebDriver = _RemoteLiveChrome

        try:
            from webdriver_manager.chrome import ChromeDriverManager

            ChromeDriverManager.install = lambda self: "/usr/bin/true"
        except ImportError:
            pass

    except Exception as exc:
        sys.stderr.write(f"[web_runner/sitecustomize] Remote hook warning: {exc}\n")

elif _CHROME_BIN:
    try:
        import selenium.webdriver as _wd
        import selenium.webdriver.chrome.webdriver as _chrome_wd
        from selenium.webdriver.chrome.options import Options as _ChromeOptions
        from selenium.webdriver.chrome.service import Service as _ChromeService

        _OrigChrome = _wd.Chrome

        class _ContainerChrome(_OrigChrome):
            """Linux container Chrome wrapper (Hugging Face Spaces / Render / single-container Docker)."""

            def __init__(self, options=None, service=None, keep_alive=True, *args, **kwargs):
                opts = options if options is not None else _ChromeOptions()

                if os.path.exists(_CHROME_BIN):
                    opts.binary_location = _CHROME_BIN

                # Strip any Windows-only user-data-dir arguments while preserving --headless choice
                opts._arguments = [
                    arg
                    for arg in getattr(opts, "_arguments", [])
                    if not (arg.startswith("--user-data-dir=") and (":" in arg.split("=", 1)[1][:3] or "\\" in arg))
                ]

                for flag in (
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                    "--disable-gpu",
                    "--window-size=1920,1080",
                ):
                    if flag not in opts._arguments:
                        opts.add_argument(flag)

                svc = service
                if svc is None and _CHROMEDRIVER_PATH and os.path.exists(_CHROMEDRIVER_PATH):
                    svc = _ChromeService(executable_path=_CHROMEDRIVER_PATH)

                super().__init__(options=opts, service=svc, keep_alive=keep_alive, *args, **kwargs)

        _wd.Chrome = _ContainerChrome
        _chrome_wd.WebDriver = _ContainerChrome

    except Exception as exc:
        sys.stderr.write(f"[web_runner/sitecustomize] Container hook warning: {exc}\n")
