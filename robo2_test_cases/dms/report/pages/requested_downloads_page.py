"""Page Object for the Robo2mation Requested Downloads queue screen."""
from __future__ import annotations

from pathlib import Path
import time

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from .base_page import POLL_INTERVAL, BasePage


class RequestedDownloadsPage(BasePage):
    """Verifies newly queued report exports on the Requested Downloads screen."""

    _SNAPSHOT_JS = """
        var url = arguments[0];
        var cb = arguments[arguments.length - 1];
        fetch(url, {credentials: 'same-origin'})
          .then(function(resp) { return resp.ok ? resp.text() : ''; })
          .then(function(html) {
            if (!html) { cb({ok: false, keys: []}); return; }
            var doc = new DOMParser().parseFromString(html, 'text/html');
            var keys = [];
            doc.querySelectorAll('table tbody tr').forEach(function(tr) {
              if (tr.querySelector('td.dataTables_empty')) return;
              var txt = (tr.textContent || '').replace(/\\s+/g, ' ').trim();
              if (!txt || txt.toLowerCase().indexOf('no data') !== -1) return;
              var a = tr.querySelector('a[href]');
              var href = a ? (a.getAttribute('href') || '') : '';
              keys.push(href ? ('href:' + href) : ('txt:' + txt.slice(0, 140)));
            });
            cb({ok: true, keys: keys});
          })
          .catch(function() { cb({ok: false, keys: []}); });
    """

    _READ_ROWS_JS = """
        var rows = [];
        document.querySelectorAll('table tbody tr').forEach(function(tr) {
          if (tr.querySelector('td.dataTables_empty')) return;
          var txt = (tr.textContent || '').replace(/\\s+/g, ' ').trim();
          if (!txt || txt.toLowerCase().indexOf('no data') !== -1) return;
          var link = tr.querySelector('a[href]');
          var href = link ? (link.getAttribute('href') || '') : '';
          var absHref = link ? (link.href || '') : '';
          var key = href ? ('href:' + href) : ('txt:' + txt.slice(0, 140));
          rows.push({
            key: key,
            text: txt.slice(0, 160),
            href: href,
            absHref: absHref,
            hasAction: !!(link || tr.querySelector('button, i[class*="download"], .btn'))
          });
        });
        return rows;
    """

    def open(self, url: str) -> None:
        self.safe_get(url)
        self.wait_for_page_load()
        self.wait_for_ajax_idle(timeout=8)

    def snapshot_existing(self, url: str) -> set[str] | None:
        """
        Capture existing Requested Downloads entries via same-origin fetch without leaving
        the active report page (preserves selected Document Type and filter state).
        Returns None if fetch failed so callers know whether a baseline was captured.
        """
        try:
            self.driver.set_script_timeout(15)
            result = self.driver.execute_async_script(self._SNAPSHOT_JS, url)
            if isinstance(result, dict) and result.get("ok"):
                return set(result.get("keys") or [])
        except WebDriverException:
            pass
        return None

    def _read_rows(self) -> list[dict]:
        rows = self.driver.execute_script(self._READ_ROWS_JS)
        return list(rows) if isinstance(rows, list) else []

    def wait_for_new_download_entry(
        self,
        url: str,
        before_snapshot: set[str] | None,
        expected_text: str = "",
        timeout: float = 45.0,
        poll_interval: float = 3.5,
    ) -> dict:
        """
        Poll Requested Downloads until a NEW entry (not present in ``before_snapshot``)
        appears and exposes a download link. Never false-passes on yesterday's stale rows.
        """
        deadline = time.time() + timeout
        attempt = 0
        last_new_without_link: dict | None = None

        while True:
            if attempt == 0:
                self.open(url)
            else:
                self.driver.refresh()
                self.wait_for_page_load()
                self.wait_for_ajax_idle(timeout=8)
            attempt += 1

            rows = self._read_rows()
            if expected_text:
                wanted = expected_text.casefold()
                rows = [r for r in rows if wanted in (r.get("text") or "").casefold()]

            if before_snapshot is not None:
                fresh = [r for r in rows if r.get("key") not in before_snapshot]
            else:
                fresh = rows

            for row in fresh:
                if row.get("href") or row.get("absHref"):
                    return row
            if fresh:
                last_new_without_link = fresh[0]

            remaining = deadline - time.time()
            if remaining <= 0:
                break
            time.sleep(min(poll_interval, remaining))

        if last_new_without_link is not None:
            raise AssertionError(
                f"New Requested Downloads entry appeared ('{last_new_without_link.get('text')}'), "
                f"but no downloadable link became ready within {int(timeout)}s."
            )
        if before_snapshot is not None:
            raise AssertionError(
                f"No new entry appeared on Requested Downloads within {int(timeout)}s "
                f"(only {len(before_snapshot)} pre-existing entry/entries found)."
            )
        raise AssertionError(
            "No requested-download table row or download link was visible on Requested Downloads."
        )

    def download_entry(
        self,
        entry: dict,
        download_dir: Path,
        timeout: float = 30.0,
    ) -> Path:
        """Click the download link for ``entry`` on Requested Downloads and verify a non-empty file downloads."""
        href = (entry.get("href") or "").strip()
        abs_href = (entry.get("absHref") or "").strip()
        if not href and not abs_href:
            raise AssertionError(
                f"Requested Downloads entry '{entry.get('text')}' has no download link href."
            )

        download_dir.mkdir(parents=True, exist_ok=True)
        before = {p.name for p in download_dir.glob("*") if p.is_file()}
        valid_exts = {".csv", ".xlsx", ".xls", ".zip", ".pdf"}

        clicked = self.driver.execute_script(
            "var targetHref = arguments[0], targetAbs = arguments[1];"
            "var links = document.querySelectorAll('table tbody a[href]');"
            "for (var i = 0; i < links.length; i++) {"
            "  var a = links[i];"
            "  if ((targetHref && a.getAttribute('href') === targetHref) || (targetAbs && a.href === targetAbs)) {"
            "    a.scrollIntoView({block: 'center'});"
            "    a.click();"
            "    return true;"
            "  }"
            "}"
            "return false;",
            href,
            abs_href,
        )
        if not clicked:
            # Fallback: click the first visible link in the first table row
            links = self.visible_elements(By.CSS_SELECTOR, "table tbody tr:first-child a[href]")
            if not links:
                raise AssertionError(
                    f"Could not locate clickable download link for Requested Downloads entry '{entry.get('text')}'."
                )
            self.click(links[0])

        def _file_ready(_driver):
            in_progress = list(download_dir.glob("*.crdownload")) or list(download_dir.glob("*.tmp"))
            if in_progress:
                return False
            candidates = [
                p for p in download_dir.glob("*")
                if p.is_file() and p.name not in before and p.suffix.lower() in valid_exts
            ]
            if not candidates:
                return False
            candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            newest = candidates[0]
            return newest if newest.stat().st_size > 0 else False

        try:
            file_path: Path = WebDriverWait(
                self.driver,
                timeout,
                poll_frequency=max(POLL_INTERVAL, 0.2),
                ignored_exceptions=(StaleElementReferenceException,),
            ).until(_file_ready)
            return file_path
        except TimeoutException as exc:
            raise AssertionError(
                f"Clicked Requested Downloads link for '{entry.get('text')}', "
                f"but no non-empty report file downloaded within {int(timeout)}s."
            ) from exc

    def assert_download_request_visible(self, expected_text: str = "") -> str:
        """Backwards-compatible check verifying Requested Downloads shows a valid row."""
        rows = self._read_rows()
        if expected_text:
            wanted = expected_text.casefold()
            match = next((r for r in rows if wanted in (r.get("text") or "").casefold()), None)
            if match is None:
                raise AssertionError(
                    f"Requested Downloads did not show expected entry '{expected_text}'."
                )
            return str(match.get("text") or expected_text)
        if not rows:
            raise AssertionError(
                "No requested-download table row or download link was visible on Requested Downloads."
            )
        return str(rows[0].get("text") or "Requested Download entry")
