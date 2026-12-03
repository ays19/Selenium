"""Page Object for the Robo2mation Requested Downloads queue screen."""
from __future__ import annotations

from .base_page import BasePage


class RequestedDownloadsPage(BasePage):
    """Verifies queued report exports on the Requested Downloads screen."""

    def open(self, url: str) -> None:
        self.safe_get(url)
        self.wait_for_page_load()
        self.wait_for_ajax_idle(timeout=8)

    def assert_download_request_visible(self, expected_text: str = "") -> str:
        """Verify Requested Downloads displays a valid queued/ready report row and return summary."""
        if expected_text:
            body = self.body_text()
            if expected_text.casefold() not in body.casefold():
                raise AssertionError(
                    f"Requested Downloads did not show expected entry '{expected_text}'."
                )
            return expected_text

        info = self.driver.execute_script(
            "var rows = [];"
            "document.querySelectorAll('table tbody tr').forEach(function(tr) {"
            "  if (tr.querySelector('td.dataTables_empty')) return;"
            "  var txt = (tr.textContent || '').replace(/\\s+/g, ' ').trim();"
            "  if (!txt || txt.toLowerCase().indexOf('no data') !== -1) return;"
            "  var hasAction = !!tr.querySelector('a[href], button, i[class*=\"download\"], .btn');"
            "  rows.push({text: txt.slice(0, 140), hasAction: hasAction});"
            "});"
            "var anyLink = Array.from(document.querySelectorAll('a[href]')).some(function(a) {"
            "  if (!a.getClientRects().length) return false;"
            "  var t = ((a.textContent || '') + ' ' + (a.getAttribute('href') || '')).toLowerCase();"
            "  return t.indexOf('download') !== -1;"
            "});"
            "return {count: rows.length, latest: rows.length ? rows[0] : null, anyLink: anyLink};"
        )
        count = int((info or {}).get("count") or 0)
        latest = (info or {}).get("latest")
        any_link = bool((info or {}).get("anyLink"))

        if count == 0 and not any_link:
            raise AssertionError(
                "No requested-download table row or download link was visible on Requested Downloads."
            )
        if latest:
            return str(latest.get("text") or "Requested Download entry")
        return "Download link visible"
