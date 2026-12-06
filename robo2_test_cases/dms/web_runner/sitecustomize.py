import os
import sys

_REMOTE_URL = os.environ.get("SELENIUM_REMOTE_URL", "").strip()

if _REMOTE_URL:
    try:
        import selenium.webdriver as _wd
        import selenium.webdriver.chrome.webdriver as _chrome_wd
        from selenium.webdriver.chrome.options import Options as _ChromeOptions
        from selenium.webdriver.remote.file_detector import LocalFileDetector

        _OrigRemote = _wd.Remote

        class _RemoteLiveChrome(_OrigRemote):
            """Drop-in replacement for webdriver.Chrome inside Docker live-view mode."""

            def __init__(self, options=None, service=None, keep_alive=True, *args, **kwargs):
                opts = options if options is not None else _ChromeOptions()

                # Clear hardcoded Windows Chrome paths if present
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

                # Route browser downloads into the folder shared with the web container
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
                # Allows send_keys(local_file_path) to upload files to the remote browser container
                self.file_detector = LocalFileDetector()

        _wd.Chrome = _RemoteLiveChrome
        _chrome_wd.WebDriver = _RemoteLiveChrome

        # Prevent webdriver-manager from failing when Chrome is only in the selenium container
        try:
            from webdriver_manager.chrome import ChromeDriverManager

            ChromeDriverManager.install = lambda self: "/usr/bin/true"
        except ImportError:
            pass

    except Exception as exc:
        sys.stderr.write(f"[web_runner/sitecustomize] Hook warning: {exc}\n")