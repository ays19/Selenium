"""Page Object for Robo2mation Core, DMS, and Workflow report screens."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import re
import time
from urllib.parse import urlparse

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select, WebDriverWait

from .base_page import POLL_INTERVAL, BasePage


class ReportPage(BasePage):
    """Encapsulates fast UI interactions and assertions for Robo2mation report pages."""

    # --- Locators & Constants ---

    ACCESS_DENIED_WORDS = (
        "permission denied",
        "access denied",
        "not authorized",
        "unauthorized",
        "not permitted",
        "you do not have permission",
        "you don't have permission",
        "insufficient permission",
        "403 forbidden",
    )
    SERVER_ERROR_WORDS = (
        "500 internal server error",
        "server error (500)",
        "traceback (most recent call last)",
    )
    DEFAULT_TABLE_SELECTORS = (
        "table.dataTable",
        ".dataTables_wrapper table",
        "table#report_table",
        "table.table",
        "main table",
        "table",
    )
    CHART_SELECTORS = (
        ".card svg",
        ".card canvas",
        "#main svg",
        "#main canvas",
        ".highcharts-container",
        ".apexcharts-canvas",
    )
    TABLE_BODY_ROW_LOCATOR = (By.CSS_SELECTOR, "tbody tr")
    TABLE_HEADER_CELL_LOCATOR = (By.CSS_SELECTOR, "thead th")
    TABLE_SEARCH_SELECTORS = (
        "input.search_in_table",
        "input[placeholder*='Type and press enter' i]",
        ".dataTables_filter input",
        "input[type='search']",
    )
    FILTER_TOGGLE_LOCATOR = (
        By.CSS_SELECTOR,
        "#filterToggle a, #filterToggle, .filter-toggler a, .filter-toggler",
    )
    FILTER_PANEL_LOCATOR = (By.CSS_SELECTOR, "#filterActionItems")
    SELECTPICKER_FILTER_SELECTOR = "#filterActionItems .bootstrap-select select.selectpicker"
    DATERANGE_INPUT_LOCATOR = (By.CSS_SELECTOR, "input[name='daterange'], input.date_input")
    DATERANGE_POPUP_LOCATOR = (By.CSS_SELECTOR, ".daterangepicker")
    DATERANGE_START_LOCATOR = (
        By.CSS_SELECTOR,
        ".daterangepicker input[name='daterangepicker_start']",
    )
    DATERANGE_END_LOCATOR = (
        By.CSS_SELECTOR,
        ".daterangepicker input[name='daterangepicker_end']",
    )
    DATERANGE_APPLY_LOCATOR = (By.CSS_SELECTOR, ".daterangepicker .applyBtn")
    DOC_TYPE_SELECT2_LOCATOR = (
        By.CSS_SELECTOR,
        "[aria-labelledby='select2-document_type-container']",
    )
    SELECT2_SEARCH_LOCATOR = (
        By.CSS_SELECTOR,
        "span.select2-container--open input.select2-search__field",
    )
    SELECT2_RESULTS_LOCATOR = (
        By.CSS_SELECTOR,
        ".select2-results__option:not(.loading-results):not(.select2-results__message)",
    )
    CUSTOM_REPORT_CARD_LOCATOR = (By.CSS_SELECTOR, "#grid_report .card")
    CUSTOM_REPORT_VIEW_LINK_LOCATOR = (By.CSS_SELECTOR, ".view-report a[href]")
    PAGE_SIZE_SELECTORS = (".dataTables_length select", "select[name$='_length']")
    FRONTEND_EXPORT_SELECTORS: dict[str, tuple[str, ...]] = {
        "copy": (".buttons-copy", "button[aria-label*='copy' i]", "[data-action='copy' i]"),
        "csv": (".buttons-csv", "button[aria-label*='csv' i]"),
        "excel": (".buttons-excel", "button[aria-label*='excel' i]"),
        "print": (".buttons-print", "button[aria-label*='print' i]"),
    }
    EXPORT_ACTION_SELECTORS: dict[str, tuple[str, ...]] = {
        "copy": (
            ".buttons-copy",
            "button[aria-label*='copy' i]",
            "a[title*='copy' i]",
            "[data-action*='copy' i]",
        ),
        "csv": (
            ".buttons-csv",
            "button[aria-label*='csv' i]",
            "a[title*='csv' i]",
            "a[href*='csv' i]",
            "[data-action*='csv' i]",
        ),
        "excel": (
            ".buttons-excel",
            "button[aria-label*='excel' i]",
            "a[title*='excel' i]",
            "a[href*='excel' i]",
            "a[href*='xlsx' i]",
            "[data-action*='excel' i]",
        ),
        "print": (
            ".buttons-print",
            "button[aria-label*='print' i]",
            "a[title*='print' i]",
            "[data-action*='print' i]",
        ),
        "download": (
            "button[title*='download' i]",
            "a[title*='download' i]",
            "button[aria-label*='download' i]",
            ".anticon-download",
            "i.fa-download",
            "i.zmdi-download",
            "#three-dot > li.dropdown > a",
        ),
    }
    QUEUED_NOTICE_WORDS = (
        "requested_downloads",
        "requested downloads",
        "requested download",
        "download link",
        "generating",
        "in background",
    )
    HEADER_SYNONYMS: dict[str, tuple[str, ...]] = {
        "users name": ("users name", "user name", "username", "user", "users"),
        "user": ("user", "users", "users name", "user name", "username", "initiator", "initiator name"),
        "all users": ("all users", "user", "users", "users name", "user name", "username"),
        "initiator name": ("initiator name", "initiator", "created by"),
        "uploader": ("uploader", "uploaded by", "user", "users name"),
        "ip address": ("ip address", "source ip", "ip"),
        "source ip": ("source ip", "ip address", "ip"),
        "ip": ("ip", "ip address", "source ip"),
        "operation": ("operation", "operations", "action", "activity"),
        "operations": ("operations", "operation", "action", "activity"),
        "all operation": ("all operation", "operation", "operations", "action", "activity"),
        "description": ("description", "details", "message", "remarks"),
        "project": ("project", "process", "project name", "process name", "workflow"),
        "process": ("process", "project", "process name", "project name", "workflow"),
        "app number": ("app number", "app id", "application id", "application number", "app no"),
        "status": ("status", "task status", "app status", "application status", "state"),
        "document name": ("document name", "document", "file name", "name"),
        "document type": ("document type", "doc type", "type"),
        "metafield": ("metafield", "meta field", "metadata", "meta"),
        "access group": ("access group", "access groups"),
        "owner group": ("owner group", "owner groups"),
        "full path": ("full path", "path", "category path"),
        "department": ("department", "sub department", "dept"),
        "request url": ("request url", "url", "endpoint", "api"),
        "method": ("method", "http method"),
        "status code": ("status code", "response code", "code"),
    }
    STANDARD_DOC_REPORT_HEADERS = frozenset({
        "uploader",
        "document name",
        "doc type",
        "document type",
        "upload time",
        "uploaded at",
        "ocr status",
        "archived at",
        "archived by",
        "action",
        "actions",
    })
    DATE_HEADER_KEYWORDS = (
        "date",
        "time",
        "created",
        "uploaded",
        "timestamp",
        "login",
        "archived",
    )

    def __init__(self, driver, wait: WebDriverWait, table_selector: str = ""):
        super().__init__(driver, wait)
        self._requested_route = ""
        self._verified_accessible_url = ""
        self._table_selectors = (
            (table_selector.strip(),) + self.DEFAULT_TABLE_SELECTORS
            if table_selector and table_selector.strip()
            else self.DEFAULT_TABLE_SELECTORS
        )

    # =========================================================================
    # 1. Navigation & Combined Single-Pass Access Checks
    # =========================================================================

    def open(self, base_url: str, route: str) -> None:
        self._requested_route = "/" + route.strip("/")
        self._verified_accessible_url = ""
        self.safe_get(base_url.rstrip("/") + self._requested_route)
        self.wait_for_page_load()
        self.wait_for_ajax_idle(timeout=10)

    def open_custom_report(self, report_name: str = "") -> str:
        """Open a saved custom report card (prefers ``report_name``, falls back to first non-empty card)."""
        try:
            self.fast_wait(12).until(
                lambda _d: bool(
                    self.driver.find_elements(By.CSS_SELECTOR, "#grid_report .card .view-report a[href]")
                )
            )
        except TimeoutException as exc:
            raise LookupError("No custom report cards were found on the Custom Report page.") from exc

        candidates: list[dict] = self.driver.execute_script(
            "var out = [];"
            "document.querySelectorAll('#grid_report .card').forEach(function(card) {"
            "  var a = card.querySelector('.view-report a[href]');"
            "  if (!a || !a.href) return;"
            "  var t = card.querySelector('.report-name');"
            "  var title = t ? ((t.textContent || t.getAttribute('title') || '').trim()) : '';"
            "  out.push({href: a.href, title: title || 'Custom Report', text: (card.textContent || '').trim()});"
            "});"
            "return out;"
        ) or []

        if not candidates:
            raise LookupError("No custom report card link was found on the Custom Report page.")

        wanted = report_name.strip().casefold()
        ordered: list[dict] = []
        if wanted:
            exact = [c for c in candidates if c["title"].casefold() == wanted]
            partial = [
                c for c in candidates
                if c not in exact and (wanted in c["title"].casefold() or wanted in c["text"].casefold())
            ]
            rest = [c for c in candidates if c not in exact and c not in partial]
            # Try named match first, but gracefully fall back to remaining cards if absent/empty
            ordered = exact + partial + rest
        else:
            ordered = candidates

        last_title = ordered[0]["title"]
        for idx, item in enumerate(ordered):
            last_title = item["title"]
            parsed_path = urlparse(item["href"]).path
            if parsed_path:
                self._requested_route = "/" + parsed_path.strip("/")
            self._verified_accessible_url = ""
            self.safe_get(item["href"])
            self.wait_for_page_load()
            self.wait_for_ajax_idle(timeout=10)
            headers, rows = self.read_table_data(max_rows=5)
            # Accept immediately if rows exist, or if it matched the requested report_name and rendered headers
            if rows or (wanted and idx == 0 and item["title"].casefold() == wanted and headers):
                return last_title
            if headers and idx == len(ordered) - 1:
                return last_title

        return last_title

    def is_access_denied(self) -> bool:
        body = self.body_text().casefold()
        title = (self.driver.title or "").casefold()
        if any(word in body or word in title for word in self.ACCESS_DENIED_WORDS):
            return True

        current = self.driver.current_url.casefold()
        if "/login" in current and "report" not in current:
            return True

        expected_slug = self._requested_route.strip("/").casefold()
        return bool(expected_slug and expected_slug not in current)

    def _probe_table_or_chart(self) -> dict:
        """Single atomic JS probe returning visible table, chart, and row state."""
        return self.driver.execute_script(
            "var tblSels = arguments[0], chartSels = arguments[1];"
            "function isVis(el) {"
            "  if (!el || !el.getClientRects().length) return false;"
            "  var st = window.getComputedStyle(el);"
            "  return st.visibility !== 'hidden' && st.display !== 'none';"
            "}"
            "var bestTable = null, fallbackTable = null, hasRows = false;"
            "for (var i = 0; i < tblSels.length; i++) {"
            "  var tbls = document.querySelectorAll(tblSels[i]);"
            "  for (var j = 0; j < tbls.length; j++) {"
            "    if (!isVis(tbls[j])) continue;"
            "    if (!fallbackTable) fallbackTable = tbls[j];"
            "    var trs = tbls[j].querySelectorAll('tbody tr');"
            "    if (trs.length) {"
            "      bestTable = tbls[j];"
            "      for (var k = 0; k < trs.length; k++) {"
            "        if (!trs[k].querySelector('td.dataTables_empty')) { hasRows = true; break; }"
            "      }"
            "      break;"
            "    }"
            "  }"
            "  if (bestTable) break;"
            "}"
            "if (!bestTable && !fallbackTable) {"
            "  var wrap = document.querySelector('.dataTables_wrapper');"
            "  if (isVis(wrap)) fallbackTable = wrap.querySelector('table') || wrap;"
            "}"
            "var chartEl = null;"
            "for (var c = 0; c < chartSels.length; c++) {"
            "  var cs = document.querySelectorAll(chartSels[c]);"
            "  for (var m = 0; m < cs.length; m++) {"
            "    if (!isVis(cs[m])) continue;"
            "    var rect = cs[m].getBoundingClientRect();"
            "    if (rect.width > 100 && rect.height > 100) { chartEl = cs[m]; break; }"
            "  }"
            "  if (chartEl) break;"
            "}"
            "return {table: bestTable || fallbackTable, hasRows: hasRows, chart: chartEl};",
            list(self._table_selectors),
            list(self.CHART_SELECTORS),
        ) or {"table": None, "hasRows": False, "chart": None}

    def report_table(self, timeout: float = 12):
        def _find_table(_driver):
            probe = self._probe_table_or_chart()
            return probe["table"] if probe.get("table") is not None else False

        try:
            table = self.fast_wait(timeout).until(_find_table)
            self.wait_for_ajax_idle(timeout=6)
            return table
        except TimeoutException:
            return None

    def assert_accessible(self, force: bool = False) -> None:
        """Verify report table or chart rendered (combined single wait; skips duplicate re-checks)."""
        current_url = self.driver.current_url
        if not force and self._verified_accessible_url and self._verified_accessible_url == current_url:
            return

        state: dict = {}

        def _ready(_driver) -> bool:
            probe = self._probe_table_or_chart()
            state.update(probe)
            if probe.get("table") is not None or probe.get("chart") is not None:
                return True
            if self.is_access_denied():
                state["denied"] = True
                return True
            return False

        try:
            self.fast_wait(14).until(_ready)
        except TimeoutException:
            state = self._probe_table_or_chart()

        self.wait_for_ajax_idle(timeout=6)
        state = self._probe_table_or_chart()
        current = self.driver.current_url.casefold()
        on_login = "/login" in current and "report" not in current
        table = state.get("table")
        chart = state.get("chart")
        has_rows = bool(state.get("hasRows"))

        if (
            (table is None and chart is None)
            or on_login
            or (not has_rows and chart is None and self.is_access_denied())
        ):
            raise AssertionError(
                f"Report page was not accessible. URL: {self.driver.current_url}; "
                f"page text: {self.body_text()[:300]}"
            )
        self._verified_accessible_url = self.driver.current_url

    def assert_denied(self) -> None:
        body = self.body_text().casefold()
        if any(err in body for err in self.SERVER_ERROR_WORDS):
            raise AssertionError(
                f"Expected access-denied response, but page returned a server error at {self.driver.current_url}."
            )

        try:
            self.fast_wait(6).until(lambda _d: self.is_access_denied())
            return
        except TimeoutException:
            pass

        if self.is_access_denied():
            return

        raise AssertionError(
            f"Expected access-denied message or redirect, but stayed on {self.driver.current_url} "
            f"without denial notice (page snippet: {self.body_text()[:200]})."
        )

    def assert_page_contains(self, expected_text: str, description: str = "element") -> None:
        if expected_text.casefold() not in self.body_text().casefold():
            raise AssertionError(f"Expected {description} '{expected_text}' was not visible on the page.")

    # =========================================================================
    # 2. Table Reading & Visibility Assertions
    # =========================================================================

    def read_table_data(self, max_rows: int = 50) -> tuple[list[str], list[list[str]]]:
        """Return (headers, rows) from the active report table (excludes empty placeholder rows)."""
        table = self.report_table(timeout=8)
        if table is None:
            return [], []

        data = self.driver.execute_script(
            "var tbl = arguments[0], limit = arguments[1];"
            "function leafHeaders(root) {"
            "  var trs = root ? root.querySelectorAll('thead tr') : [];"
            "  if (!trs.length) return [];"
            "  return Array.from(trs[trs.length - 1].querySelectorAll('th'))"
            "    .map(function(th) { return (th.textContent || '').trim(); });"
            "}"
            "var headers = leafHeaders(tbl);"
            "if (!headers.some(Boolean)) {"
            "  var wrap = tbl.closest('.dataTables_wrapper');"
            "  if (wrap) headers = leafHeaders(wrap.querySelector('.dataTables_scrollHead'));"
            "}"
            "var rows = [];"
            "var trs = tbl.querySelectorAll('tbody tr');"
            "for (var i = 0; i < trs.length && rows.length < limit; i++) {"
            "  if (trs[i].querySelector('td.dataTables_empty')) continue;"
            "  var cells = Array.from(trs[i].querySelectorAll('td'))"
            "    .map(function(td) { return (td.textContent || '').trim(); });"
            "  if (cells.length) rows.push(cells);"
            "}"
            "return {headers: headers, rows: rows};",
            table,
            max_rows,
        )
        if not data:
            return [], []
        return data.get("headers") or [], data.get("rows") or []

    def row_count(self) -> int:
        _headers, rows = self.read_table_data(max_rows=500)
        return len(rows)

    def total_items_count(self) -> int:
        """Parse total matching items from `.dataTables_info` (e.g. '1-100 of 30,349 items' -> 30349)."""
        info_text = (
            self.driver.execute_script(
                "var infos = document.querySelectorAll('.dataTables_info');"
                "for (var i = 0; i < infos.length; i++) {"
                "  if (infos[i].getClientRects().length) return (infos[i].textContent || '').trim();"
                "}"
                "return '';"
            )
            or ""
        )
        match = re.search(r"\bof\s+([\d,]+)\s+(?:items|entries|records)\b", info_text, flags=re.IGNORECASE)
        if match:
            try:
                return int(match.group(1).replace(",", ""))
            except ValueError:
                pass
        return self.row_count()

    def assert_has_rows(self, context: str = "report") -> int:
        self.assert_accessible()
        count = self.row_count()
        if count == 0:
            raise AssertionError(f"Expected data rows for {context}, but the report table was empty.")
        return count

    def assert_headers_present(self, expected_columns: list[str]) -> None:
        headers, _rows = self.read_table_data(max_rows=1)
        norm_headers = [self.normalize(h) for h in headers if h]
        if not norm_headers:
            raise AssertionError("No table column headers were found on the report page.")

        missing = [
            col for col in expected_columns
            if not any(self.normalize(col) in h for h in norm_headers)
        ]
        if missing:
            raise AssertionError(
                f"Missing expected report columns: {missing}. Visible headers: {headers}"
            )

    def table_text(self) -> str:
        probe = self._probe_table_or_chart()
        if probe.get("table") is not None:
            return probe["table"].text or ""
        if probe.get("chart") is not None:
            return probe["chart"].text or self.body_text()
        table = self.report_table(timeout=4)
        if table is not None:
            return table.text or ""
        raise AssertionError("The report data table was not found.")

    def assert_table_contains(
        self, expected_text: str, description: str, timeout: float | None = None
    ) -> None:
        if not expected_text:
            raise LookupError(f"Expected value for {description} is empty.")

        wanted_low = expected_text.casefold()

        def _row_visible(_driver) -> bool:
            probe = self._probe_table_or_chart()
            tbl = probe.get("table")
            if tbl is not None:
                txt = self.driver.execute_script("return arguments[0].textContent || '';", tbl) or ""
                return wanted_low in txt.casefold()
            chart = probe.get("chart")
            if chart is not None:
                return wanted_low in (chart.text or self.body_text()).casefold()
            return False

        waiter = self.fast_wait(timeout if timeout is not None else 12)
        try:
            found = waiter.until(_row_visible)
        except TimeoutException as exc:
            raise AssertionError(
                f"Expected {description} '{expected_text}' was not found in the report rows."
            ) from exc
        if not found:
            raise AssertionError(
                f"Expected {description} '{expected_text}' was not found in the report rows."
            )

    @staticmethod
    def _cell_matches_username(cell: str, username: str) -> bool:
        """Exact token match for a username cell — prevents 'ahsan' matching 'Ahsan Yasir Sharar (sharar)'."""
        u_low = (username or "").strip().casefold()
        if not u_low:
            return False
        raw = " ".join((cell or "").split()).strip()
        if not raw:
            return False
        low = raw.casefold()
        paren_matches = re.findall(r"\(([^()]+)\)", low)
        if paren_matches:
            return any(tok.strip() == u_low for tok in paren_matches)
        if low == u_low:
            return True
        return bool(re.search(rf"(?<![a-z0-9._-]){re.escape(u_low)}(?![a-z0-9._-])", low))

    def assert_table_contains_user(
        self, username: str, description: str, timeout: float | None = None
    ) -> None:
        """Verify at least one visible row explicitly belongs to ``username`` via exact token matching."""
        if not username:
            raise LookupError(f"Expected username for {description} is empty.")

        def _user_visible(_driver) -> bool:
            _headers, rows = self.read_table_data(max_rows=100)
            if rows:
                return any(
                    self._cell_matches_username(c, username)
                    for row in rows
                    for c in row
                )
            return False

        waiter = self.fast_wait(timeout if timeout is not None else 12)
        try:
            found = waiter.until(_user_visible)
        except TimeoutException as exc:
            raise AssertionError(
                f"Expected {description} for user '{username}' was not found in the report rows."
            ) from exc
        if not found:
            raise AssertionError(
                f"Expected {description} for user '{username}' was not found in the report rows."
            )

    @classmethod
    def _row_exposes_other_user(
        cls, cells: list[str], unexpected_text: str, allow_with_text: str = ""
    ) -> bool:
        other_clean = unexpected_text.strip()
        own_clean = allow_with_text.strip()
        if not other_clean or not any(cls._cell_matches_username(c, other_clean) for c in cells if c):
            return False
        if not own_clean:
            return True
        has_own_cell = any(cls._cell_matches_username(c, own_clean) for c in cells if c)
        return not has_own_cell

    def assert_table_not_contains(
        self, unexpected_text: str, description: str, allow_with_text: str = ""
    ) -> None:
        if not unexpected_text:
            return
        if allow_with_text:
            _headers, rows = self.read_table_data(max_rows=100)
            if rows:
                for cells in rows:
                    if self._row_exposes_other_user(cells, unexpected_text, allow_with_text):
                        raise AssertionError(
                            f"Unexpected {description} '{unexpected_text}' was visible in a restricted report."
                        )
                return

        if unexpected_text.casefold() in self.table_text().casefold():
            raise AssertionError(
                f"Unexpected {description} '{unexpected_text}' was visible in a restricted report."
            )

    def assert_only_own_user_rows(self, own_username: str, max_rows: int = 100) -> None:
        """Verify no visible row exposes ANY other user's exclusive record on an own-scope report."""
        own_low = (own_username or "").strip().casefold()
        if not own_low:
            return
        headers, rows = self.read_table_data(max_rows=max_rows)
        if not rows:
            return

        user_header_keywords = (
            "user",
            "initiator",
            "participant",
            "uploader",
            "created by",
            "updated by",
            "owner",
        )
        user_cols = (
            [
                i for i, h in enumerate(headers)
                if any(kw in self.normalize(h) for kw in user_header_keywords)
            ]
            if len(headers) == len(rows[0])
            else []
        )
        placeholders = {"", "n/a", "-", "none", "null"}

        for row in rows:
            row_has_own = any(
                self._cell_matches_username(c, own_username)
                for c in row
            )
            if row_has_own:
                continue

            if user_cols:
                for idx in user_cols:
                    if idx >= len(row):
                        continue
                    cell = " ".join((row[idx] or "").split()).strip()
                    if cell.casefold() in placeholders:
                        continue
                    match = re.search(r"\(([^()]+)\)", cell)
                    extracted = (match.group(1) if match else cell).strip().casefold()
                    if extracted and extracted not in placeholders and extracted != own_low:
                        raise AssertionError(
                            f"Restricted own-scope report for '{own_username}' leaked another user's row: '{cell}'."
                        )
            else:
                for raw in row:
                    cell = " ".join((raw or "").split()).strip()
                    match = re.search(r"\(([a-zA-Z0-9._-]+)\)", cell)
                    if match and match.group(1).strip().casefold() != own_low:
                        raise AssertionError(
                            f"Restricted own-scope report for '{own_username}' leaked another user's row: '{cell}'."
                        )

    def assert_has_other_user_record(self, own_username: str, max_rows: int = 100) -> str:
        """Verify at least one visible table row belongs to a user other than ``own_username``."""
        self.assert_accessible()
        headers, rows = self.read_table_data(max_rows=max_rows)
        if not rows:
            raise AssertionError(
                f"Expected data rows for other-user check (excluding '{own_username}'), but the table was empty."
            )

        own_low = own_username.strip().casefold()
        user_header_keywords = (
            "user",
            "initiator",
            "participant",
            "uploader",
            "created by",
            "updated by",
            "owner",
        )
        user_cols = (
            [
                i for i, h in enumerate(headers)
                if any(kw in self.normalize(h) for kw in user_header_keywords)
            ]
            if len(headers) == len(rows[0])
            else []
        )
        placeholders = {"", "n/a", "-", "none", "null"}

        for row in rows:
            row_has_own = any(
                self._cell_matches_username(c, own_username)
                for c in row
            )
            if row_has_own:
                continue

            if user_cols:
                for idx in user_cols:
                    if idx >= len(row):
                        continue
                    cell = " ".join((row[idx] or "").split()).strip()
                    if cell.casefold() in placeholders:
                        continue
                    match = re.search(r"\(([^()]+)\)", cell)
                    extracted = (match.group(1) if match else cell).strip().casefold()
                    if extracted and extracted not in placeholders and extracted != own_low:
                        return cell
            else:
                for raw in row:
                    cell = " ".join((raw or "").split()).strip()
                    match = re.search(r"\(([a-zA-Z0-9._-]+)\)", cell)
                    if match and match.group(1).strip().casefold() != own_low:
                        return cell

        raise AssertionError(
            f"No record belonging to a user other than '{own_username}' was found in the report rows."
        )

    # =========================================================================
    # 3. Dropdowns (Document Type Select2, User Selector, Selectpicker)
    # =========================================================================

    def has_document_type_selector(self) -> bool:
        return bool(self.visible_elements(*self.DOC_TYPE_SELECT2_LOCATOR))

    def _open_doc_type_select2(self):
        containers = self.visible_elements(*self.DOC_TYPE_SELECT2_LOCATOR)
        if not containers:
            raise LookupError("Document Type Select2 dropdown was not found on this report.")

        self.click(containers[0])
        if not self.visible_elements(*self.SELECT2_SEARCH_LOCATOR):
            self.driver.execute_script(
                "if (window.jQuery && window.jQuery('#document_type').length) {"
                "  window.jQuery('#document_type').select2('open');"
                "} else {"
                "  arguments[0].dispatchEvent(new MouseEvent('mousedown', {bubbles: true}));"
                "}",
                containers[0],
            )
        return self.fast_wait(8).until(
            lambda _d: (self.visible_elements(*self.SELECT2_SEARCH_LOCATOR) or [None])[0]
        )

    def _pick_doc_type_once(self, term: str) -> tuple[str, int]:
        """Search Select2 for ``term``, pick best matching option, and return (selected_label, total_options)."""
        search_box = self._open_doc_type_select2()
        search_box.clear()
        if term:
            search_box.send_keys(term)
            if not (search_box.get_attribute("value") or "").strip():
                self.driver.execute_script(
                    "arguments[0].value = arguments[1];"
                    "arguments[0].dispatchEvent(new Event('input', {bubbles: true}));"
                    "arguments[0].dispatchEvent(new KeyboardEvent('keyup', {bubbles: true}));",
                    search_box,
                    term,
                )

        skip_phrases = ("searching", "loading", "no results", "could not be loaded", "please enter")
        total_seen = [0]

        def _matching_option(_driver):
            opts = []
            for el in self.visible_elements(*self.SELECT2_RESULTS_LOCATOR):
                txt = (el.text or "").strip()
                if txt and not any(sp in txt.casefold() for sp in skip_phrases):
                    opts.append((el, txt))
            if not opts:
                return False
            total_seen[0] = len(opts)
            wanted = (term or "").strip().casefold()
            if not wanted:
                return opts[0]
            exact = next((pair for pair in opts if pair[1].casefold() == wanted), None)
            leaf_exact = next(
                (pair for pair in opts if pair[1].strip("/").split("/")[-1].strip().casefold() == wanted),
                None,
            )
            partial = next((pair for pair in opts if wanted in pair[1].casefold()), None)
            return exact or leaf_exact or partial or opts[0]

        option_el, selected_label = self.fast_wait(10).until(_matching_option)
        self.driver.execute_script(
            "if (window.jQuery) { window.jQuery(arguments[0]).trigger('mouseup'); }"
            "else { arguments[0].dispatchEvent(new MouseEvent('mouseup', {bubbles: true})); }",
            option_el,
        )
        self.wait_for_ajax_idle(timeout=8)
        return selected_label, total_seen[0]

    def select_document_type(
        self,
        doc_type: str = "",
        candidates: list[str] | tuple[str, ...] = (),
        prefer_rows: bool = True,
    ) -> str:
        """Select a Document Type in Select2, automatically trying fallback candidates if the first has 0 rows."""
        ordered_terms: list[str] = []
        for t in ([doc_type] if doc_type else []) + list(candidates) + [""]:
            cleaned = (t or "").strip()
            if cleaned not in ordered_terms:
                ordered_terms.append(cleaned)

        chosen_label = ""
        tried_labels: set[str] = set()
        for idx, term in enumerate(ordered_terms):
            try:
                label, _count = self._pick_doc_type_once(term)
            except TimeoutException:
                try:
                    self.driver.find_element(By.TAG_NAME, "body").send_keys(Keys.ESCAPE)
                except Exception:
                    pass
                continue

            chosen_label = label
            if label.casefold() in tried_labels:
                continue
            tried_labels.add(label.casefold())

            if not prefer_rows or idx == len(ordered_terms) - 1:
                return chosen_label
            if self.row_count() > 0:
                return chosen_label

        if not chosen_label:
            raise LookupError(f"Could not select any Document Type matching {ordered_terms}.")
        return chosen_label

    def user_dropdown_options_text(self) -> str:
        """Return concatenated lowercase text of all <select><option> items on the page."""
        return (
            self.driver.execute_script(
                "return Array.from(document.querySelectorAll('select option'))"
                ".map(function(o){return o.textContent || '';}).join(' ');"
            )
            or ""
        ).casefold()

    def _visible_user_select2_container(self):
        """Return the visible Select2 single container for the page's User selector (skipping global search #documentType)."""
        return self.driver.execute_script(
            "var nodes = document.querySelectorAll('span.select2-selection--single');"
            "for (var i = 0; i < nodes.length; i++) {"
            "  var el = nodes[i];"
            "  if (!el.getClientRects().length) continue;"
            "  if (el.closest('#dms_search_form, #search_modal, .modal')) continue;"
            "  var lbl = (el.getAttribute('aria-labelledby') || '').toLowerCase();"
            "  if (lbl.indexOf('documenttype') !== -1) continue;"
            "  return el;"
            "}"
            "return null;"
        )

    def _query_select2_user_options(self, search_term: str = "") -> list[str]:
        """Open a remote-AJAX Select2 user selector (if present) and read its dropdown options."""
        container = self._visible_user_select2_container()
        if container is None:
            return []
        try:
            self.click(container)
            search_inputs = self.fast_wait(3).until(
                lambda _d: self.visible_elements(By.CSS_SELECTOR, ".select2-container--open input.select2-search__field") or False
            )
            if search_inputs and search_term:
                self.set_value(search_inputs[0], search_term)
                time.sleep(0.35)
                self.wait_for_ajax_idle(timeout=6)

            def _opts_ready(_d):
                els = self.visible_elements(By.CSS_SELECTOR, ".select2-results__option[role='treeitem'], .select2-results__option")
                labels = []
                for el in els:
                    txt = " ".join((el.text or "").split()).strip()
                    low = txt.casefold()
                    if not txt or any(k in low for k in ("searching", "loading", "no results")):
                        continue
                    labels.append(txt)
                return labels or False

            try:
                labels = self.fast_wait(5).until(_opts_ready)
            except TimeoutException:
                labels = []
            try:
                self.driver.find_element(By.TAG_NAME, "body").send_keys(Keys.ESCAPE)
            except Exception:
                pass
            return list(dict.fromkeys(labels)) if isinstance(labels, list) else []
        except Exception:
            try:
                self.driver.find_element(By.TAG_NAME, "body").send_keys(Keys.ESCAPE)
            except Exception:
                pass
            return []

    def user_dropdown_options(self, search_term: str = "") -> list[str]:
        """Return distinct non-placeholder option labels from non-DataTables-length <select> or Select2 AJAX dropdowns."""
        raw = (
            self.driver.execute_script(
                "var out = [];"
                "document.querySelectorAll('select').forEach(function(sel) {"
                "  if (sel.closest('.dataTables_length')) return;"
                "  Array.from(sel.options || []).forEach(function(o) {"
                "    var val = (o.value || '').trim();"
                "    var txt = (o.textContent || '').replace(/\\s+/g, ' ').trim();"
                "    if (!txt) return;"
                "    var low = txt.toLowerCase();"
                "    if (!val && (low.indexOf('select') === 0 || low.indexOf('all ') === 0 || low === 'all')) return;"
                "    if (low === 'select' || low === 'select user' || low === 'all users' || low === 'all') return;"
                "    out.push(txt);"
                "  });"
                "});"
                "return out;"
            )
            or []
        )
        seen: set[str] = set()
        unique: list[str] = []
        for item in raw:
            text = str(item).strip()
            key = text.casefold()
            if key and key not in seen:
                seen.add(key)
                unique.append(text)
        # If the DOM <select> only holds 1 currently-selected option (remote AJAX Select2), query Select2 options too
        if len(unique) <= 1:
            for item in self._query_select2_user_options(search_term=search_term):
                key = item.casefold()
                if key and key not in seen:
                    seen.add(key)
                    unique.append(item)
        return unique

    def select_user_from_dropdown(self, username: str) -> str:
        """Select a user from a static <select> or remote-AJAX Select2 dropdown using exact username token matching."""
        wanted = username.strip()

        # 1. Try static <select> options with exact username token matching first
        for select_el in self.visible_elements(By.CSS_SELECTOR, "select"):
            try:
                in_len = self.driver.execute_script(
                    "return !!arguments[0].closest('.dataTables_length');", select_el
                )
                if in_len:
                    continue
                select = Select(select_el)
                match = next(
                    (o for o in select.options if self._cell_matches_username(o.text, wanted)),
                    None,
                )
                if match is not None:
                    select.select_by_visible_text(match.text)
                    self.wait_for_ajax_idle(timeout=8)
                    return match.text.strip()
            except StaleElementReferenceException:
                continue

        # 2. Try hidden selectpicker <select> with exact username token matching
        selected = self.driver.execute_script(
            "var wanted = arguments[0].toLowerCase();"
            "var tokenRe = new RegExp('(^|[^a-z0-9._-])' + wanted.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&') + '($|[^a-z0-9._-])');"
            "for (var s of document.querySelectorAll('select')) {"
            "  if (s.closest('.dataTables_length')) continue;"
            "  var opts = Array.from(s.options);"
            "  var match = opts.find(function(o) {"
            "    var t = (o.textContent || '').trim().toLowerCase();"
            "    var m = t.match(/\\(([^()]+)\\)/g);"
            "    if (m) return m.some(function(p){ return p.slice(1, -1).trim() === wanted; });"
            "    return t === wanted || tokenRe.test(t);"
            "  });"
            "  if (match) {"
            "    s.value = match.value;"
            "    if (window.jQuery && window.jQuery.fn && window.jQuery.fn.selectpicker) {"
            "      window.jQuery(s).selectpicker('val', match.value).trigger('change');"
            "    } else {"
            "      s.dispatchEvent(new Event('change', {bubbles: true}));"
            "      if (window.jQuery) window.jQuery(s).trigger('change');"
            "    }"
            "    return match.textContent.trim();"
            "  }"
            "}"
            "return null;",
            wanted,
        )
        if selected:
            self.wait_for_ajax_idle(timeout=8)
            return selected

        # 3. Try remote-AJAX Select2 user selector (e.g. Document Type Accessibility Report)
        container = self._visible_user_select2_container()
        if container is not None:
            self.click(container)
            search_inputs = self.fast_wait(4).until(
                lambda _d: self.visible_elements(By.CSS_SELECTOR, ".select2-container--open input.select2-search__field") or False
            )
            if search_inputs:
                self.set_value(search_inputs[0], wanted)
                time.sleep(0.35)
                self.wait_for_ajax_idle(timeout=6)

            def _find_s2_match(_d):
                els = self.visible_elements(By.CSS_SELECTOR, ".select2-results__option[role='treeitem'], .select2-results__option")
                for el in els:
                    txt = " ".join((el.text or "").split()).strip()
                    if not txt or any(k in txt.casefold() for k in ("searching", "loading", "no results")):
                        continue
                    if self._cell_matches_username(txt, wanted):
                        return (el, txt)
                return False

            try:
                opt_el, opt_txt = self.fast_wait(6).until(_find_s2_match)
                self.driver.execute_script(
                    "if (window.jQuery) { window.jQuery(arguments[0]).trigger('mouseup'); }"
                    "else { arguments[0].dispatchEvent(new MouseEvent('mouseup', {bubbles: true})); }",
                    opt_el,
                )
                self.wait_for_ajax_idle(timeout=8)
                return opt_txt
            except TimeoutException:
                try:
                    self.driver.find_element(By.TAG_NAME, "body").send_keys(Keys.ESCAPE)
                except Exception:
                    pass

        raise LookupError(f"User '{username}' was not found in the user filter dropdown.")

    def _open_filter_panel(self) -> None:
        panels = self.driver.find_elements(*self.FILTER_PANEL_LOCATOR)
        if not panels:
            return
        panel = panels[0]
        classes = (panel.get_attribute("class") or "").split()
        visible_toggles = self.visible_elements(
            By.CSS_SELECTOR, "#filterActionItems .bootstrap-select button.dropdown-toggle"
        )
        if "close" not in classes and visible_toggles:
            return

        toggles = self.visible_elements(*self.FILTER_TOGGLE_LOCATOR)
        if not toggles:
            return
        self.click(toggles[0])
        try:
            self.fast_wait(4).until(
                lambda _d: "close" not in (panel.get_attribute("class") or "").split()
                or bool(
                    self.visible_elements(
                        By.CSS_SELECTOR,
                        "#filterActionItems .bootstrap-select button.dropdown-toggle",
                    )
                )
            )
        except TimeoutException:
            pass

    def _selectpicker_descriptors(self) -> list[tuple[int, object, str, set[str], list[str]]]:
        selects = self.driver.find_elements(By.CSS_SELECTOR, self.SELECTPICKER_FILTER_SELECTOR)
        if not selects:
            return []
        metadata = self.driver.execute_script(
            "return arguments[0].map(function(sel) {"
            "  var wrap = sel.closest('.bootstrap-select');"
            "  var btn = wrap ? wrap.querySelector('button.dropdown-toggle') : null;"
            "  var opts = Array.from(sel.options || []).map(function(o){"
            "    return {val: o.value || '', text: (o.textContent || '').trim()};"
            "  });"
            "  var firstOpt = opts.length ? opts[0].text : '';"
            "  return {id: sel.id || '', name: sel.name || '',"
            "          dataId: btn ? (btn.getAttribute('data-id') || '') : '',"
            "          title: btn ? (btn.getAttribute('title') || '') : '',"
            "          firstOpt: firstOpt || '', opts: opts};"
            "});",
            selects,
        ) or []

        descriptors = []
        for idx, (sel, meta) in enumerate(zip(selects, metadata)):
            raw = " ".join(str(meta.get(k) or "") for k in ("id", "name", "dataId", "title", "firstOpt"))
            desc = self.normalize(raw)
            valid_opts = [
                o["text"]
                for o in (meta.get("opts") or [])
                if o.get("val") and o.get("text") and not o["text"].strip().casefold().startswith("all ")
            ]
            descriptors.append((idx, sel, desc, set(desc.split()), valid_opts))
        return descriptors

    def _match_selectpicker_filters(
        self, filters: dict[str, str]
    ) -> list[tuple[object, str, str, list[str]]] | None:
        descriptors = self._selectpicker_descriptors()
        if not descriptors:
            return None

        used_indices: set[int] = set()
        matched = []
        for label, value in filters.items():
            wanted = self.normalize(label)
            terms = [wanted]
            if wanted.startswith("all "):
                terms.append(wanted[4:].strip())
            for term in list(terms):
                if term.endswith("s") and len(term) > 1:
                    terms.append(term[:-1])
            for syn in self.HEADER_SYNONYMS.get(wanted, ()):
                if syn not in terms:
                    terms.append(syn)
            terms = [t for t in dict.fromkeys(terms) if t]

            best_score, best_entry = 0, None
            for entry in descriptors:
                idx, _sel, desc, words, _opts = entry
                if idx in used_indices:
                    continue
                score = 0
                for rank, term in enumerate(terms):
                    bonus = max(1, len(terms) - rank)
                    if desc == term:
                        cand = 40 + bonus
                    elif f" {term} " in f" {desc} " or term in words:
                        cand = 30 + bonus
                    elif term in desc:
                        cand = 20 + bonus
                    else:
                        cand = 0
                    score = max(score, cand)
                if score > best_score:
                    best_score, best_entry = score, entry

            if best_entry is None:
                return None
            used_indices.add(best_entry[0])
            matched.append((best_entry[0], best_entry[1], label, value, best_entry[4]))

        matched.sort(key=lambda item: item[0])
        return [(sel, label, value, valid_opts) for _idx, sel, label, value, valid_opts in matched]

    def _select_selectpicker_option(self, select_el, label: str, value: str) -> str:
        chosen = self.driver.execute_script(
            "var sel = arguments[0], wanted = (arguments[1] || '').trim().toLowerCase();"
            "var allOpts = Array.from(sel.options || []).map(function(o, idx) {"
            "  return {index: idx, value: o.value, text: (o.textContent || '').trim()};"
            "});"
            "var opts = allOpts.filter(function(o) { return wanted === '' || o.value !== ''; });"
            "var match = opts.find(function(o) { return o.text.toLowerCase() === wanted; })"
            "  || opts.find(function(o) { return o.text.toLowerCase().indexOf('(' + wanted + ')') !== -1; })"
            "  || opts.find(function(o) { return o.text.toLowerCase().indexOf(wanted) !== -1; })"
            "  || opts.find(function(o) { return o.value.toLowerCase() === wanted; });"
            "if (!match) return null;"
            "match.duplicateValue = allOpts.filter(function(o) { return o.value === match.value; }).length > 1;"
            "return match;",
            select_el,
            value,
        )
        if not chosen:
            raise LookupError(f"Option '{value}' not found in '{label}' filter dropdown.")

        self.driver.execute_script(
            "var sel = arguments[0], val = arguments[1], optIndex = arguments[2], dup = arguments[3];"
            "if (dup) {"
            "  sel.selectedIndex = optIndex;"
            "  if (window.jQuery && window.jQuery.fn && window.jQuery.fn.selectpicker) {"
            "    window.jQuery(sel).selectpicker('render').trigger('change');"
            "  } else {"
            "    sel.dispatchEvent(new Event('change', {bubbles: true}));"
            "  }"
            "} else if (window.jQuery && window.jQuery.fn && window.jQuery.fn.selectpicker) {"
            "  window.jQuery(sel).selectpicker('val', val).trigger('change');"
            "} else {"
            "  sel.value = val;"
            "  sel.dispatchEvent(new Event('change', {bubbles: true}));"
            "  if (window.jQuery) window.jQuery(sel).trigger('change');"
            "}",
            select_el,
            chosen["value"],
            chosen["index"],
            bool(chosen.get("duplicateValue")),
        )
        self.wait_for_ajax_idle(timeout=8)
        return chosen["text"]

    # =========================================================================
    # 4. Live-Validated Search, Filter & Date Range
    # =========================================================================

    def _table_search_input(self):
        for selector in self.TABLE_SEARCH_SELECTORS:
            for elem in self.visible_elements(By.CSS_SELECTOR, selector):
                el_id = (elem.get_attribute("id") or "").casefold()
                placeholder = (elem.get_attribute("placeholder") or "").casefold()
                if el_id != "search_text" and "search documents" not in placeholder:
                    return elem
        return None

    def resolve_available_labels(
        self,
        labels: list[str],
        optional_labels: set[str] | tuple[str, ...] = (),
        fallback_map: dict[str, str] | None = None,
    ) -> list[str]:
        """Resolve requested filter/search labels against controls & headers actually on the page."""
        if not optional_labels and not fallback_map:
            return list(labels)

        headers, _rows = self.read_table_data(max_rows=1)
        norm_headers = [self.normalize(h) for h in headers if h]
        sp_descs = [d[2] for d in self._selectpicker_descriptors()]
        optional_norm = {self.normalize(x) for x in optional_labels}
        fallbacks = fallback_map or {}

        def _exists(lbl: str) -> bool:
            w = self.normalize(lbl)
            cands = (w,) + self.HEADER_SYNONYMS.get(w, ())
            if any(any(t == h or t in h for h in norm_headers) for t in cands if t):
                return True
            if any(any(t in desc for desc in sp_descs) for t in cands if t):
                return True
            try:
                self.find_labeled_field(lbl)
                return True
            except LookupError:
                return False

        resolved: list[str] = []
        for lbl in labels:
            if _exists(lbl):
                resolved.append(lbl)
            elif lbl in fallbacks and _exists(fallbacks[lbl]):
                resolved.append(fallbacks[lbl])
            elif self.normalize(lbl) in optional_norm:
                continue
            else:
                resolved.append(lbl)
        return resolved or list(labels)

    def _clean_discovered_value(self, label: str, raw_text: str) -> str:
        text = " ".join(ln.strip() for ln in (raw_text or "").splitlines() if ln.strip()).strip()
        if not text or text.casefold() in {"n/a", "-", "none", "null"}:
            return ""
        wanted = self.normalize(label)
        if wanted in {"user", "users", "users name", "all users", "initiator name", "uploader"}:
            match = re.search(r"\(([^()]+)\)\s*$", text)
            return match.group(1).strip() if match else text
        if wanted in {"project", "process"}:
            return re.sub(r"\s*\([^)]*\)\s*$", "", text).strip() or text
        return text

    def discover_filter_values(self, labels: list[str]) -> dict[str, str]:
        """Read consistent sample values from a loaded report row (plus selectpicker options as fallback)."""
        if not labels:
            return {}
        headers, rows = self.read_table_data(max_rows=35)
        norm_headers = [self.normalize(h) for h in headers]
        col_map: dict[str, int] = {}

        for label in labels:
            wanted = self.normalize(label)
            candidates = tuple(dict.fromkeys((wanted,) + self.HEADER_SYNONYMS.get(wanted, ())))
            col_idx = next(
                (i for term in candidates for i, h in enumerate(norm_headers) if h == term),
                None,
            )
            if col_idx is None:
                col_idx = next(
                    (i for term in candidates for i, h in enumerate(norm_headers) if term and term in h),
                    None,
                )
            if wanted == "metafield" and rows:
                meta_cols = [
                    i for term in candidates for i, h in enumerate(norm_headers)
                    if term and (h == term or term in h)
                ]
                fallback_cols = [
                    i for i, h in enumerate(norm_headers)
                    if h
                    and h not in self.STANDARD_DOC_REPORT_HEADERS
                    and i not in col_map.values()
                ]
                candidate_cols = list(dict.fromkeys(meta_cols + fallback_cols))
                col_idx = next(
                    (
                        i for i in candidate_cols
                        if any(
                            self._clean_discovered_value(label, row[i] if i < len(row) else "")
                            for row in rows
                        )
                    ),
                    col_idx,
                )
            if col_idx is not None:
                col_map[label] = col_idx

        discovered: dict[str, str] = {}
        if col_map and rows:
            # Prefer a single row that has non-empty values for every mapped column
            for row in rows:
                candidate_vals = {}
                for label, idx in col_map.items():
                    cleaned = self._clean_discovered_value(label, row[idx] if idx < len(row) else "")
                    if not cleaned:
                        candidate_vals = {}
                        break
                    candidate_vals[label] = cleaned
                if candidate_vals:
                    discovered.update(candidate_vals)
                    break

            if not discovered:
                for label, idx in col_map.items():
                    for row in rows:
                        cleaned = self._clean_discovered_value(label, row[idx] if idx < len(row) else "")
                        if cleaned:
                            discovered[label] = cleaned
                            break

        # Supplement any remaining missing labels from selectpicker dropdown options
        still_missing = [lbl for lbl in labels if lbl not in discovered]
        if still_missing:
            sp_matches = self._match_selectpicker_filters({lbl: "" for lbl in still_missing})
            if sp_matches:
                table_blob = " ".join(" ".join(r) for r in rows).casefold() if rows else ""
                for _sel, lbl, _val, valid_opts in sp_matches:
                    if not valid_opts:
                        continue
                    in_table = next(
                        (
                            self._clean_discovered_value(lbl, opt)
                            for opt in valid_opts
                            if self._clean_discovered_value(lbl, opt).casefold() in table_blob
                        ),
                        "",
                    )
                    chosen_opt = in_table or self._clean_discovered_value(lbl, valid_opts[0])
                    if chosen_opt:
                        discovered[lbl] = chosen_opt

        return discovered

    def validate_or_discover_filters(
        self, labels: list[str], configured: dict[str, str]
    ) -> dict[str, str]:
        """Keep configured filter values when present in live data/options; otherwise substitute live values."""
        _headers, rows = self.read_table_data(max_rows=40)
        table_blob = " ".join(" ".join(r) for r in rows).casefold() if rows else ""
        live = self.discover_filter_values(labels)

        final: dict[str, str] = {}
        for lbl in labels:
            cfg_val = (configured.get(lbl) or "").strip()
            live_val = (live.get(lbl) or "").strip()
            if cfg_val and (not table_blob or cfg_val.casefold() in table_blob):
                final[lbl] = cfg_val
            elif live_val:
                final[lbl] = live_val
            elif cfg_val:
                final[lbl] = cfg_val
        return final

    def _find_column_index(self, headers: list[str], label: str) -> int | None:
        norm_headers = [self.normalize(h) for h in headers]
        wanted = self.normalize(label)
        candidates = tuple(dict.fromkeys((wanted,) + self.HEADER_SYNONYMS.get(wanted, ())))
        idx = next((i for term in candidates for i, h in enumerate(norm_headers) if h == term), None)
        if idx is not None:
            return idx
        return next(
            (i for term in candidates for i, h in enumerate(norm_headers) if term and term in h),
            None,
        )

    def _assert_rows_match_value(
        self, label: str, value: str, max_rows: int = 25, *, strict_column: bool = False
    ) -> None:
        """Verify every visible row matches ``value`` (target column only when ``strict_column=True``)."""
        headers, rows = self.read_table_data(max_rows=max_rows)
        if not rows:
            raise AssertionError(f"Filter/Search '{label}={value}' returned 0 rows.")

        val_clean = (value or "").strip()
        val_low = val_clean.casefold()
        paren_match = re.search(r"\(([^()]+)\)", val_clean)
        tokens = [val_low]
        if paren_match:
            inner = paren_match.group(1).strip().casefold()
            if inner and inner not in tokens:
                tokens.append(inner)
        # Also allow leaf doc-type token (e.g. '/Parent/aa/' -> 'aa')
        leaf = val_clean.strip("/").split("/")[-1].strip().casefold()
        if leaf and leaf not in tokens:
            tokens.append(leaf)

        col_idx = self._find_column_index(headers, label)

        non_matching = []
        for r in rows:
            if col_idx is not None and col_idx < len(r):
                cell_low = (r[col_idx] or "").casefold()
                row_hit = any(tok in cell_low for tok in tokens)
                if not row_hit and not strict_column:
                    # Also accept match in any cell (e.g. combined User/Action column in global search)
                    row_hit = any(tok in (c or "").casefold() for c in r for tok in tokens)
            else:
                row_hit = any(tok in (c or "").casefold() for c in r for tok in tokens)
            if not row_hit:
                non_matching.append(r)

        if non_matching:
            raise AssertionError(
                f"Only matching rows should be shown for '{label}={value}', "
                f"but found {len(non_matching)} non-matching row(s); first: {non_matching[0]}"
            )

    def apply_label_filters(
        self,
        filters: dict[str, str],
        expected_text: str = "",
        search_mode: str = "auto",
    ) -> dict[str, str]:
        if not filters:
            raise LookupError("No filter field values were provided for this test case.")

        mode = (search_mode or "auto").strip().casefold()
        before_total = self.total_items_count()
        _bh, before_rows = self.read_table_data(max_rows=15)

        # Path 0 (filter mode): Document Type Select2 filter when filtering solely by Document Type
        if (
            mode == "filter"
            and len(filters) == 1
            and self.normalize(next(iter(filters))) == "document type"
            and self.has_document_type_selector()
        ):
            lbl, val = next(iter(filters.items()))
            chosen = self.select_document_type(val, candidates=[val], prefer_rows=True)
            self._assert_rows_match_value(lbl, chosen)
            return {lbl: chosen}

        # Path 1: Bootstrap selectpicker filter panel (skip first if explicitly testing text Search box)
        selectpicker_matches = (
            None
            if (mode == "search" and self._table_search_input() is not None)
            else self._match_selectpicker_filters(filters)
        )
        if selectpicker_matches is not None:
            all_selects = self.driver.find_elements(By.CSS_SELECTOR, self.SELECTPICKER_FILTER_SELECTOR)
            targets = [
                (
                    sel,
                    sel.get_attribute("id") or "",
                    all_selects.index(sel) if sel in all_selects else -1,
                    label,
                    value,
                    valid_opts,
                )
                for sel, label, value, valid_opts in selectpicker_matches
            ]
            self._open_filter_panel()
            applied: dict[str, str] = {}
            for t_idx, (sel, el_id, dom_pos, label, value, valid_opts) in enumerate(targets):
                def _refreshed_sel():
                    try:
                        _ = sel.tag_name
                        return sel
                    except StaleElementReferenceException:
                        if el_id:
                            return self.driver.find_element(By.ID, el_id)
                        refreshed = self.driver.find_elements(
                            By.CSS_SELECTOR, self.SELECTPICKER_FILTER_SELECTOR
                        )
                        return refreshed[dom_pos] if 0 <= dom_pos < len(refreshed) else sel

                cand_val = value
                if t_idx > 0 and self.row_count() > 0:
                    live_after = self.discover_filter_values([label]).get(label, "")
                    if live_after:
                        cand_val = live_after

                try:
                    chosen_txt = self._select_selectpicker_option(_refreshed_sel(), label, cand_val)
                except LookupError:
                    if not valid_opts:
                        raise
                    fallback_val = self._clean_discovered_value(label, valid_opts[0]) or valid_opts[0]
                    chosen_txt = self._select_selectpicker_option(_refreshed_sel(), label, fallback_val)

                # If a second dropdown option was incompatible with the first, try up to 4 options
                if t_idx > 0 and self.row_count() == 0 and len(valid_opts) > 1:
                    for alt_opt in valid_opts[:5]:
                        alt_val = self._clean_discovered_value(label, alt_opt) or alt_opt
                        if alt_val.casefold() == (cand_val or "").casefold():
                            continue
                        chosen_txt = self._select_selectpicker_option(_refreshed_sel(), label, alt_val)
                        if self.row_count() > 0:
                            break

                applied[label] = self._clean_discovered_value(label, chosen_txt) or cand_val

            self.assert_has_rows("filtered report")
            headers, after_rows = self.read_table_data(max_rows=25)
            checked_any_col = False
            for lbl, val in applied.items():
                if self._find_column_index(headers, lbl) is not None:
                    self._assert_rows_match_value(lbl, val, strict_column=True)
                    checked_any_col = True

            if expected_text:
                self.assert_table_contains(expected_text, "filtered result", timeout=6)
            elif not checked_any_col:
                after_total = self.total_items_count()
                if before_total > 0 and after_total == before_total and after_rows[:15] == before_rows:
                    # Verify at least one matching token appears in the filtered table
                    last_val = list(applied.values())[-1]
                    self.assert_table_contains(last_val, "filtered result", timeout=6)
            return applied

        # Path 2: Dedicated labeled form inputs (skip when explicitly testing table search box,
        # and ensure multi-label filters map to distinct inputs rather than overwriting a single search box).
        if mode != "search" or self._table_search_input() is None:
            try:
                resolved_fields: list[tuple[str, str, object]] = []
                for label, value in filters.items():
                    field = self.find_labeled_field(label)
                    resolved_fields.append((label, value, field))
                unique_ids = {getattr(f, "id", id(f)) for _, _, f in resolved_fields}
                if len(resolved_fields) > 1 and len(unique_ids) < len(resolved_fields):
                    raise LookupError("Multiple labels resolved to the same single search input.")
                fallback_field = None
                for label, value, field in resolved_fields:
                    self.set_value(field, value)
                    fallback_field = field
                self.apply_form(fallback_field)
                self.wait_for_ajax_idle(timeout=8)
                for label, value in filters.items():
                    self._assert_rows_match_value(label, value, strict_column=(mode == "filter"))
                if expected_text:
                    self.assert_table_contains(expected_text, "filtered result")
                return dict(filters)
            except LookupError:
                if mode == "filter" or self._table_search_input() is None:
                    raise

        if mode == "filter":
            raise LookupError(
                f"Dedicated filter control(s) for {list(filters.keys())} were not found (refusing text-search fallback)."
            )

        # Path 3: Single DataTable search input (search EVERY configured label and strictly verify ALL rows)
        applied_search: dict[str, str] = {}
        for label, value in filters.items():
            search_box = self._table_search_input()
            if search_box is None:
                raise LookupError(f"Report search input not found when searching '{label}'.")
            prev_total = self.total_items_count()
            _ph, prev_rows = self.read_table_data(max_rows=10)
            self.set_value(search_box, value)
            search_box.send_keys(Keys.ENTER)

            # Wait briefly for DataTables AJAX/redraw to START or table content to change
            # so subsequent checks never read stale rows from the previous query.
            def _search_started_or_changed(_d) -> bool:
                busy = bool(
                    self.driver.execute_script(
                        "var spins = document.querySelectorAll(arguments[0]);"
                        "for (var i = 0; i < spins.length; i++) {"
                        "  if (spins[i].getClientRects().length) {"
                        "    var st = window.getComputedStyle(spins[i]);"
                        "    if (st.visibility !== 'hidden' && st.display !== 'none' && parseFloat(st.opacity || '1') > 0) return true;"
                        "  }"
                        "}"
                        "return !!(window.jQuery && window.jQuery.active > 0);",
                        self.LOADING_INDICATORS_SELECTOR,
                    )
                )
                if busy:
                    return True
                if self.total_items_count() != prev_total:
                    return True
                _nh, new_rows = self.read_table_data(max_rows=10)
                return new_rows != prev_rows

            try:
                WebDriverWait(self.driver, 2.0, poll_frequency=0.05).until(_search_started_or_changed)
            except TimeoutException:
                pass
            self.wait_for_ajax_idle(timeout=10)

            sp_fallback = None if mode == "search" else self._match_selectpicker_filters({label: value})
            used_sp = False
            try:
                self.assert_table_contains(
                    value,
                    f"search result for '{label}'",
                    timeout=5 if sp_fallback else 10,
                )
            except AssertionError:
                if not sp_fallback:
                    raise
                search_box = self._table_search_input()
                if search_box is not None:
                    search_box.click()
                    search_box.send_keys(Keys.CONTROL, "a", Keys.BACKSPACE, Keys.ENTER)
                    self.wait_for_ajax_idle(timeout=6)
                self._open_filter_panel()
                sp_el, sp_label, sp_val, _opts = sp_fallback[0]
                chosen_txt = self._select_selectpicker_option(sp_el, sp_label, sp_val)
                value = self._clean_discovered_value(label, chosen_txt) or sp_val
                used_sp = True

            # Strictly verify EVERY visible row matches this searched value (allowing async DataTables
            # redraw to finish if a slow response arrives right after the initial check).
            match_deadline = time.monotonic() + 4.0
            while True:
                try:
                    self._assert_rows_match_value(label, value)
                    break
                except AssertionError:
                    if time.monotonic() >= match_deadline:
                        raise
                    self.wait_for_ajax_idle(timeout=3)
                    time.sleep(0.2)
            applied_search[label] = value
            if used_sp and self.row_count() == 0:
                raise AssertionError(f"Filter '{label}={value}' returned 0 rows.")

        if expected_text:
            self.assert_table_contains(expected_text, "filtered result")
        return applied_search

    @staticmethod
    def _parse_date(raw: str) -> datetime | None:
        text = (raw or "").strip()
        for fmt in ("%d-%m-%y", "%d-%m-%Y", "%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
        return None

    @staticmethod
    def _parse_table_cell_date(cell_text: str) -> datetime | None:
        """Parse common Robo2mation table date formats (e.g. 'Nov 17th 2026', '2026-11-17')."""
        cleaned = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", cell_text or "", flags=re.IGNORECASE)

        patterns = (
            (r"\b([A-Za-z]{3}\s+\d{1,2},?\s+\d{4})\b", ("%b %d %Y", "%b %d, %Y")),
            (r"\b(\d{1,2}-[A-Za-z]{3}-\d{4})\b", ("%d-%b-%Y",)),
            (r"\b(\d{4}-\d{2}-\d{2})\b", ("%Y-%m-%d",)),
            (r"\b(\d{2}-\d{2}-\d{4})\b", ("%d-%m-%Y",)),
        )
        for pattern, formats in patterns:
            match = re.search(pattern, cleaned)
            if not match:
                continue
            token = match.group(1)
            for fmt in formats:
                try:
                    return datetime.strptime(token, fmt)
                except ValueError:
                    continue
        return None

    def _format_for_picker(self, raw: str, sample_value: str) -> str:
        parsed = self._parse_date(raw)
        if parsed is None:
            return raw
        sample = (sample_value or "").strip()
        if "/" in sample:
            return parsed.strftime("%m/%d/%Y")
        if "-" in sample:
            parts = sample.split("-")
            if len(parts[0]) == 4:
                return parsed.strftime("%Y-%m-%d")
            return parsed.strftime("%d-%m-%Y" if len(parts[-1]) == 4 else "%d-%m-%y")
        return raw

    def _apply_daterangepicker(self, picker_input, date_from: str, date_to: str) -> None:
        self.click(picker_input)
        try:
            self.fast_wait(4).until(
                lambda _d: self.visible_elements(*self.DATERANGE_POPUP_LOCATOR)
            )
        except TimeoutException:
            pass

        custom_ranges = self.driver.execute_script(
            "return Array.from(document.querySelectorAll('.daterangepicker li')).filter(function(li) {"
            "  return li.getClientRects().length && (li.textContent || '').toLowerCase().indexOf('custom') !== -1;"
            "});"
        ) or []
        if custom_ranges:
            self.click(custom_ranges[0])
            try:
                self.fast_wait(3).until(
                    lambda _d: self.visible_elements(*self.DATERANGE_START_LOCATOR)
                )
            except TimeoutException:
                pass

        start_els = self.visible_elements(*self.DATERANGE_START_LOCATOR)
        end_els = self.visible_elements(*self.DATERANGE_END_LOCATOR)
        if start_els and end_els:
            start_el, end_el = start_els[0], end_els[0]
            sample = start_el.get_attribute("value") or ""
            self.set_value(start_el, self._format_for_picker(date_from, sample))
            self.set_value(end_el, self._format_for_picker(date_to, sample))
            end_el.send_keys(Keys.TAB)
            apply_btns = self.visible_elements(*self.DATERANGE_APPLY_LOCATOR)
            if apply_btns:
                self.click(apply_btns[0])
            else:
                end_el.send_keys(Keys.ENTER)
            return

        sample = picker_input.get_attribute("value") or ""
        sep = " - " if " - " in sample else (" to " if " to " in sample else " - ")
        first_part = sample.split(sep)[0].strip() if sep in sample else sample
        combined = (
            f"{self._format_for_picker(date_from, first_part)}"
            f"{sep}{self._format_for_picker(date_to, first_part)}"
        )
        self.driver.execute_script(
            "arguments[0].removeAttribute('readonly');"
            "arguments[0].value = arguments[1];"
            "arguments[0].dispatchEvent(new Event('input', {bubbles: true}));"
            "arguments[0].dispatchEvent(new Event('change', {bubbles: true}));",
            picker_input,
            combined,
        )
        apply_btns = self.visible_elements(*self.DATERANGE_APPLY_LOCATOR)
        if apply_btns:
            self.click(apply_btns[0])
        else:
            picker_input.send_keys(Keys.ENTER)

    def _assert_table_dates_in_range(self, date_from: str, date_to: str) -> None:
        """If the report has a date column, verify every visible row falls inside [date_from, date_to]."""
        start_dt = self._parse_date(date_from)
        end_dt = self._parse_date(date_to)
        if not start_dt or not end_dt:
            return

        headers, rows = self.read_table_data(max_rows=25)
        if not headers or not rows:
            return

        date_col = next(
            (
                i for i, h in enumerate(headers)
                if any(kw in self.normalize(h) for kw in self.DATE_HEADER_KEYWORDS)
            ),
            None,
        )
        if date_col is None:
            return

        min_date = start_dt.date() - timedelta(days=1)
        max_date = end_dt.date() + timedelta(days=1)

        for row in rows:
            if date_col >= len(row):
                continue
            parsed = self._parse_table_cell_date(row[date_col])
            if parsed and not (min_date <= parsed.date() <= max_date):
                raise AssertionError(
                    f"Row date '{row[date_col]}' is outside the selected range ({date_from} to {date_to})."
                )

    def has_date_range_input(
        self,
        from_selector: str = "input[type='date']:first-of-type",
        to_selector: str = "input[type='date']:last-of-type",
    ) -> bool:
        """Return True if this report page exposes a date-range input (opening filter bar if needed)."""
        if (
            (self.visible_elements(By.CSS_SELECTOR, from_selector) and self.visible_elements(By.CSS_SELECTOR, to_selector))
            or self.visible_elements(*self.DATERANGE_INPUT_LOCATOR)
        ):
            return True
        self._open_filter_panel()
        return bool(
            (self.visible_elements(By.CSS_SELECTOR, from_selector) and self.visible_elements(By.CSS_SELECTOR, to_selector))
            or self.visible_elements(*self.DATERANGE_INPUT_LOCATOR)
        )

    def narrow_to_frontend_limit(self, max_items: int = 99) -> int:
        """
        Ensure DataTables total filtered items <= ``max_items`` (100-row threshold in datatable_v1)
        so clicking CSV/Excel triggers a direct Front-End browser download rather than Back-End queue.
        """
        total = self.total_items_count()
        if 0 < total <= max_items:
            return total

        # 1. Search by Row 1's unique App ID / App Number when that column exists (e.g. wf_activity, overall_monitor)
        search_box = self._table_search_input()
        id_vals = self.discover_filter_values(["App Number", "Document Name"])
        unique_term = id_vals.get("App Number") or id_vals.get("Document Name") or ""
        if search_box is not None and unique_term:
            self.set_value(search_box, unique_term)
            search_box.send_keys(Keys.ENTER)
            self.wait_for_ajax_idle(timeout=8)
            total = self.total_items_count()
            if 0 < total <= max_items:
                return total

        # 2. Narrow to Row 1's exact calendar day when a daterange picker exists (e.g. wf_settings_activity)
        if self.has_date_range_input():
            headers, rows = self.read_table_data(max_rows=5)
            date_col = next(
                (
                    i for i, h in enumerate(headers)
                    if any(kw in self.normalize(h) for kw in self.DATE_HEADER_KEYWORDS)
                ),
                None,
            )
            target_dt = None
            if date_col is not None:
                for r in rows:
                    if date_col < len(r):
                        target_dt = self._parse_table_cell_date(r[date_col])
                        if target_dt:
                            break
            day_str = (target_dt or datetime.now()).strftime("%d-%m-%Y")
            self.apply_date_range(day_str, day_str, verify_effect=False)
            total = self.total_items_count()
            if 0 < total <= max_items:
                return total

        # 3. Also combine with Process / User selectpicker filter or table search from Row 1 if still > max_items
        for lbl in ("Process", "User", "Operation"):
            val = self.discover_filter_values([lbl]).get(lbl, "")
            if not val:
                continue
            sp = self._match_selectpicker_filters({lbl: val})
            if sp:
                self._open_filter_panel()
                sel, sp_lbl, sp_val, _opts = sp[0]
                try:
                    self._select_selectpicker_option(sel, sp_lbl, sp_val)
                except LookupError:
                    pass
            else:
                sb = self._table_search_input()
                if sb is not None:
                    self.set_value(sb, val)
                    sb.send_keys(Keys.ENTER)
                    self.wait_for_ajax_idle(timeout=8)
            total = self.total_items_count()
            if 0 < total <= max_items:
                return total

        return self.total_items_count()

    def _submit_date_range_once(
        self,
        date_from: str,
        date_to: str,
        from_selector: str = "input[type='date']:first-of-type",
        to_selector: str = "input[type='date']:last-of-type",
    ) -> None:
        from_fields = self.visible_elements(By.CSS_SELECTOR, from_selector)
        to_fields = self.visible_elements(By.CSS_SELECTOR, to_selector)

        if not (from_fields and to_fields):
            picker_inputs = self.visible_elements(*self.DATERANGE_INPUT_LOCATOR)
            if not picker_inputs:
                toggles = self.visible_elements(*self.FILTER_TOGGLE_LOCATOR)
                if toggles:
                    self.click(toggles[0])
                    try:
                        self.fast_wait(4).until(
                            lambda _d: self.visible_elements(*self.DATERANGE_INPUT_LOCATOR)
                            or self.visible_elements(By.CSS_SELECTOR, from_selector)
                        )
                    except TimeoutException:
                        pass
            from_fields = self.visible_elements(By.CSS_SELECTOR, from_selector)
            to_fields = self.visible_elements(By.CSS_SELECTOR, to_selector)
            picker_inputs = self.visible_elements(*self.DATERANGE_INPUT_LOCATOR)
        else:
            picker_inputs = []

        if from_fields and to_fields:
            self.set_value(from_fields[0], date_from)
            self.set_value(to_fields[0], date_to)
            self.apply_form(to_fields[0])
        elif picker_inputs:
            self._apply_daterangepicker(picker_inputs[0], date_from, date_to)
        else:
            raise LookupError("Date range input fields were not found on this report page.")

        self.wait_for_ajax_idle(timeout=8)

    def apply_date_range(
        self,
        date_from: str,
        date_to: str,
        expected_text: str = "",
        from_selector: str = "input[type='date']:first-of-type",
        to_selector: str = "input[type='date']:last-of-type",
        verify_effect: bool = True,
    ) -> tuple[str, str, str]:
        if not date_from or not date_to:
            raise LookupError("Date range values (from/to) are required.")

        before_headers, before_rows = self.read_table_data(max_rows=25)
        before_total = self.total_items_count()

        # If the report has a date column and Row 1 is older than date_from, anchor range to Row 1
        eff_from, eff_to = date_from, date_to
        date_col = next(
            (
                i for i, h in enumerate(before_headers)
                if any(kw in self.normalize(h) for kw in self.DATE_HEADER_KEYWORDS)
            ),
            None,
        )
        start_dt = self._parse_date(date_from)
        end_dt = self._parse_date(date_to)
        if date_col is not None and before_rows and start_dt and end_dt:
            row_dt = None
            for r in before_rows[:10]:
                if date_col < len(r):
                    row_dt = self._parse_table_cell_date(r[date_col])
                    if row_dt:
                        break
            if row_dt and not (start_dt.date() <= row_dt.date() <= end_dt.date()):
                span = max(1, (end_dt - start_dt).days)
                eff_from = (row_dt - timedelta(days=span)).strftime("%d-%m-%Y")
                eff_to = row_dt.strftime("%d-%m-%Y")

        self._submit_date_range_once(eff_from, eff_to, from_selector, to_selector)
        if self.report_table(timeout=8) is None:
            raise AssertionError("Report table was not visible after applying the date range.")

        after_headers, after_rows = self.read_table_data(max_rows=25)
        after_total = self.total_items_count()
        if before_total > 0 and not after_rows:
            raise AssertionError(
                f"Date range ({eff_from} to {eff_to}) returned 0 rows even though {before_total} baseline rows existed."
            )

        self._assert_table_dates_in_range(eff_from, eff_to)
        if expected_text and expected_text.strip() != "*":
            self.assert_table_contains(expected_text, "date-filtered result")

        note = f"{after_total} row(s)"
        # Prove the date filter actually filters (not a dead UI control) if baseline didn't already narrow
        # or if the report has no date column (e.g. Page Count / KPI reports)
        needs_negative_proof = verify_effect and before_total > 0 and (
            date_col is None or (after_total == before_total and after_rows == before_rows)
        )
        if needs_negative_proof:
            self._submit_date_range_once("01-01-2015", "02-01-2015", from_selector, to_selector)
            _ph, past_rows = self.read_table_data(max_rows=25)
            past_total = self.total_items_count()
            changed = (past_total < before_total) or (past_rows != before_rows)
            # Restore positive date range so the PASS screenshot displays filtered data
            self._submit_date_range_once(eff_from, eff_to, from_selector, to_selector)
            if not changed:
                raise AssertionError(
                    f"Date range filter had no effect: applying 01-01-2015 to 02-01-2015 left "
                    f"table unchanged ({past_total} items, identical rows)."
                )
            note = f"{after_total} row(s); negative range 2015 verified ({past_total} row(s)/updated)"

        return eff_from, eff_to, note

    # =========================================================================
    # 5. Sorting, Page Size & Export / Downloads
    # =========================================================================

    @classmethod
    def _is_column_sorted(cls, values: list[str], direction: str = "") -> tuple[bool, str]:
        """Verify non-empty column cell values are monotonically sorted in ``direction`` ('asc'|'desc'|'')."""
        placeholders = {"", "-", "n/a", "none", "null"}
        clean = [" ".join((v or "").split()).strip() for v in values]
        non_empty = [v for v in clean if v.casefold() not in placeholders]
        if len(non_empty) < 2 or len(set(v.casefold() for v in non_empty)) < 2:
            return True, "uniform"

        # Try date sort keys first if every non-empty cell parses as a date
        parsed_dates = [cls._parse_table_cell_date(v) for v in non_empty]
        if all(d is not None for d in parsed_dates):
            key_sets = [[d for d in parsed_dates]]
        else:
            # Pure numeric strings may be sorted numerically (INT/DECIMAL) or lexicographically (VARCHAR App Numbers)
            key_sets = []
            try:
                nums = [float(v.replace(",", "")) for v in non_empty]
                key_sets.append(nums)
            except ValueError:
                pass
            # Also accept standard casefold and alphanumeric-normalized keys (covers DB VARCHAR collations)
            key_sets.append([v.casefold() for v in non_empty])
            key_sets.append([re.sub(r"[^a-z0-9]", "", v.casefold()) for v in non_empty])

        wanted_dirs = [direction] if direction in ("asc", "desc") else ["asc", "desc"]
        for keys in key_sets:
            for d in wanted_dirs:
                if d == "asc" and all(keys[i] <= keys[i + 1] for i in range(len(keys) - 1)):
                    return True, "asc"
                if d == "desc" and all(keys[i] >= keys[i + 1] for i in range(len(keys) - 1)):
                    return True, "desc"

        # Report the first violating pair for clear failure diagnostics
        keys0 = key_sets[0]
        check_dir = direction if direction in ("asc", "desc") else "asc"
        for i in range(len(keys0) - 1):
            bad = (keys0[i] > keys0[i + 1]) if check_dir == "asc" else (keys0[i] < keys0[i + 1])
            if bad:
                return False, f"'{non_empty[i]}' appeared before '{non_empty[i + 1]}' (expected {check_dir})"
        return False, f"not sorted ({check_dir})"

    def sort_columns(self, labels: list[str]) -> None:
        table = self.report_table(timeout=8)
        if table is None:
            raise AssertionError("Cannot sort because the report table is missing.")

        headers = [
            h for h in table.find_elements(*self.TABLE_HEADER_CELL_LOCATOR)
            if h.is_displayed() and h.text.strip()
        ] or [
            h for h in self.visible_elements(*self.TABLE_HEADER_CELL_LOCATOR)
            if h.text.strip()
        ]
        if not headers:
            raise LookupError("The report table has no visible column headers.")

        targets = labels or [headers[0].text.strip()]
        for label in targets:
            wanted = self.normalize(label)
            candidates = (wanted,) + self.HEADER_SYNONYMS.get(wanted, ())

            if wanted == "any":
                sortable_headers = [
                    h for h in headers if "sorting" in (h.get_attribute("class") or "").casefold()
                ] or list(headers)
                _h_scan, rows_scan = self.read_table_data(max_rows=20)
                placeholders = {"", "-", "n/a", "none", "null"}
                target = next(
                    (
                        h for h in sortable_headers
                        if len(
                            {
                                " ".join((r[headers.index(h)] or "").split()).strip().casefold()
                                for r in rows_scan
                                if headers.index(h) < len(r)
                                and " ".join((r[headers.index(h)] or "").split()).strip().casefold() not in placeholders
                            }
                        ) >= 2
                    ),
                    sortable_headers[0],
                )
            else:
                target = next(
                    (
                        h for h in headers
                        if any(
                            term == self.normalize(h.text) or term in self.normalize(h.text)
                            for term in candidates
                        )
                    ),
                    None,
                )

            if target is None:
                available = [h.text.strip() for h in headers]
                raise LookupError(
                    f"Sortable column '{label}' not found. Visible columns: {available}"
                )

            col_index = headers.index(target)
            target_name = target.text.strip() or label
            clicks_to_verify = 2 if wanted == "any" else 1

            for click_num in range(clicks_to_verify):
                if click_num > 0:
                    try:
                        _ = target.tag_name
                    except StaleElementReferenceException:
                        refreshed = [
                            h for h in self.visible_elements(*self.TABLE_HEADER_CELL_LOCATOR)
                            if h.text.strip()
                        ]
                        if col_index < len(refreshed):
                            target = refreshed[col_index]
                _hdrs, rows_before = self.read_table_data(max_rows=20)
                col_before = [r[col_index] for r in rows_before if col_index < len(r)]
                header_before = (
                    f"{target.get_attribute('class') or ''}|{target.get_attribute('aria-sort') or ''}"
                )

                self.click(target)
                self.wait_for_ajax_idle(timeout=8)

                def _sort_changed(_driver) -> bool:
                    try:
                        header_now = (
                            f"{target.get_attribute('class') or ''}|{target.get_attribute('aria-sort') or ''}"
                        )
                        if header_now != header_before:
                            return True
                    except StaleElementReferenceException:
                        return True
                    _h, rows_now = self.read_table_data(max_rows=20)
                    col_now = [r[col_index] for r in rows_now if col_index < len(r)]
                    return bool(col_now and col_now != col_before)

                try:
                    self.fast_wait(4).until(_sort_changed)
                except TimeoutException as exc:
                    if len(set(col_before)) > 1:
                        raise AssertionError(
                            f"Clicking column header '{target_name}' did not trigger sorting or reorder rows."
                        ) from exc

                self.wait_for_ajax_idle(timeout=6)
                direction = ""
                try:
                    aria = (target.get_attribute("aria-sort") or "").casefold()
                    cls_attr = (target.get_attribute("class") or "").casefold()
                    if "ascending" in aria or "sorting_asc" in cls_attr:
                        direction = "asc"
                    elif "descending" in aria or "sorting_desc" in cls_attr:
                        direction = "desc"
                except StaleElementReferenceException:
                    direction = ""

                _h, rows_after = self.read_table_data(max_rows=20)
                col_after = [r[col_index] for r in rows_after if col_index < len(r)]
                is_sorted, detail = self._is_column_sorted(col_after, direction=direction)
                if not is_sorted:
                    raise AssertionError(
                        f"Column '{target_name}' header toggled ({direction or 'unknown'}), "
                        f"but visible rows are NOT sorted: {detail}."
                    )
                if click_num == 0 and detail == "uniform":
                    break

    def choose_page_size(self, size: str = "10") -> None:
        custom_toggle_sel = ".dataTables_length .length_change > a, .length-option .dropdown > a"
        try:
            self.fast_wait(10).until(
                lambda _d: any(
                    self.visible_elements(By.CSS_SELECTOR, sel)
                    for sel in (*self.PAGE_SIZE_SELECTORS, custom_toggle_sel)
                )
            )
        except TimeoutException:
            pass

        for selector in self.PAGE_SIZE_SELECTORS:
            fields = self.visible_elements(By.CSS_SELECTOR, selector)
            if fields:
                select = Select(fields[0])
                if size.casefold() == "all":
                    opt = next(
                        (
                            o for o in select.options
                            if "all" in o.text.casefold() or o.get_attribute("value") == "-1"
                        ),
                        None,
                    )
                    if opt is None:
                        raise LookupError("The table has no 'All' page-size option.")
                    select.select_by_value(opt.get_attribute("value"))
                else:
                    select.select_by_visible_text(size)
                self.wait_for_ajax_idle(timeout=8)
                self._verify_page_size_applied(size)
                return

        toggles = self.visible_elements(By.CSS_SELECTOR, custom_toggle_sel)
        if toggles:
            wanted = size.strip().casefold()
            current_els = self.visible_elements(
                By.CSS_SELECTOR, ".dataTables_length #current-length, .length-option #current-length"
            )
            if current_els and (current_els[0].text or "").strip().casefold() == wanted:
                return

            menu_sel = (
                ".dataTables_length .length_change .dropdown-menu, "
                ".length-option .dropdown-menu"
            )
            option_sel = (
                ".dataTables_length .length_change .dropdown-menu a, "
                ".length-option .dropdown-menu a"
            )
            options = []
            for _attempt in range(2):
                self.click(toggles[0])
                try:
                    def _menu_ready(_d):
                        menus = self.visible_elements(By.CSS_SELECTOR, menu_sel)
                        if not menus:
                            return False
                        all_opts = self.driver.find_elements(By.CSS_SELECTOR, option_sel)
                        vis_opts = self.visible_elements(By.CSS_SELECTOR, option_sel)
                        if all_opts and len(vis_opts) == len(all_opts):
                            return vis_opts
                        return False

                    options = self.fast_wait(2.5).until(_menu_ready)
                    break
                except TimeoutException:
                    if self.visible_elements(By.CSS_SELECTOR, menu_sel):
                        options = self.driver.find_elements(By.CSS_SELECTOR, option_sel)
                        if options:
                            break
                    options = []

            target = next(
                (
                    opt for opt in options
                    if (
                        wanted == "all"
                        and (
                            "all" in (opt.get_attribute("textContent") or "").casefold()
                            or (opt.get_attribute("data-value") or "") == "-1"
                        )
                    )
                    or (opt.get_attribute("data-value") or "").strip().casefold() == wanted
                    or (opt.get_attribute("textContent") or "").strip().casefold() == wanted
                ),
                None,
            )
            if target is None:
                available = [
                    (opt.get_attribute("data-value") or opt.get_attribute("textContent") or "").strip()
                    for opt in options
                ]
                raise LookupError(f"Page-size option '{size}' not found. Available: {available}")
            if target.is_displayed():
                self.click(target)
            else:
                self.driver.execute_script("arguments[0].click();", target)
            try:
                self.fast_wait(4).until(
                    lambda _d: any(
                        (el.text or "").strip().casefold() == wanted
                        for el in self.visible_elements(
                            By.CSS_SELECTOR,
                            ".dataTables_length #current-length, .length-option #current-length",
                        )
                    )
                )
            except TimeoutException:
                pass
            self.wait_for_ajax_idle(timeout=8)
            self._verify_page_size_applied(size)
            return

        raise LookupError("The report page-size selector was not found.")

    def _verify_page_size_applied(self, size: str) -> None:
        """Verify changing page size actually updated rendered row count when dataset exceeds previous cap."""
        if not size.strip().isdigit():
            return
        wanted_n = int(size.strip())
        total = self.total_items_count()
        rows_now = self.row_count()
        if rows_now > wanted_n:
            raise AssertionError(
                f"Page size set to {wanted_n}, but table rendered {rows_now} rows."
            )
        if total >= wanted_n and wanted_n <= 500 and rows_now < min(wanted_n, 101):
            # When switching e.g. 100 -> 500 on a report with >= 500 items, row_count must exceed 100
            if wanted_n > 100 and rows_now <= 100:
                raise AssertionError(
                    f"Page size set to {wanted_n} (total items={total}), but table still rendered only {rows_now} rows."
                )

    def select_first_row_if_selectable(self) -> None:
        """Select the first table row checkbox in a single JS call when row checkboxes exist."""
        self.driver.execute_script(
            "var tbl = document.querySelector('table.dataTable, .dataTables_wrapper table, table#report_table, main table');"
            "if (!tbl) return;"
            "var cbs = tbl.querySelectorAll('tbody input[type=\"checkbox\"], tbody .ant-checkbox-input, tbody td.select-checkbox');"
            "if (!cbs.length) return;"
            "for (var i = 0; i < cbs.length; i++) {"
            "  if (cbs[i].checked || (cbs[i].className || '').indexOf('checked') !== -1) return;"
            "}"
            "var first = cbs[0];"
            "if (first.getClientRects().length) { first.click(); }"
            "else {"
            "  var wrap = first.closest('label, td, span');"
            "  if (wrap) wrap.click();"
            "}"
        )

    def _find_export_item(self, key: str, mode: str = "auto"):
        """Locate a visible export control for ``key`` in one fast JS query."""
        if mode == "frontend" and key in self.FRONTEND_EXPORT_SELECTORS:
            for selector in self.FRONTEND_EXPORT_SELECTORS[key]:
                matches = self.visible_elements(By.CSS_SELECTOR, selector)
                if matches:
                    return matches[0]

        if mode != "backend":
            for selector in self.EXPORT_ACTION_SELECTORS.get(key, ()):
                matches = self.visible_elements(By.CSS_SELECTOR, selector)
                if matches:
                    return matches[0]

        return self.driver.execute_script(
            "var key = arguments[0], mode = arguments[1];"
            "function norm(s) { return (s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim(); }"
            "function isVis(el) {"
            "  if (!el || !el.getClientRects().length) return false;"
            "  var st = window.getComputedStyle(el);"
            "  return st.visibility !== 'hidden' && st.display !== 'none';"
            "}"
            "var sel = mode === 'backend'"
            "  ? '.dropdown-menu li, .dropdown-menu a, .ant-dropdown-menu-item, [id*=\"backend\" i], [data-action*=\"backend\" i], a[href*=\"export\" i], button, a'"
            "  : '.ant-dropdown-menu-item, .dropdown-menu li, .dropdown-menu a, .dt-button-collection a, .dt-button-collection button, button, a, li[role=\"menuitem\"], span.buttons-csv, span.buttons-excel, input[type=\"button\"], input[type=\"submit\"]';"
            "var nodes = document.querySelectorAll(sel);"
            "var fallback = null;"
            "for (var i = 0; i < nodes.length; i++) {"
            "  var el = nodes[i];"
            "  if (!isVis(el)) continue;"
            "  var txt = norm(el.textContent || el.value || el.title || el.getAttribute('aria-label') || el.getAttribute('data-original-title') || '');"
            "  var words = txt ? txt.split(' ') : [];"
            "  if (txt === key || words.indexOf(key) !== -1) {"
            "    if (mode === 'backend' && el.classList && (el.classList.contains('buttons-csv') || el.classList.contains('buttons-excel'))) {"
            "      if (!fallback) fallback = el;"
            "      continue;"
            "    }"
            "    return el;"
            "  }"
            "}"
            "return fallback;",
            key,
            mode,
        )

    def _export_dropdown_triggers(self, mode: str = "auto") -> list:
        triggers = []
        for selector in self.EXPORT_ACTION_SELECTORS["download"]:
            triggers.extend(self.visible_elements(By.CSS_SELECTOR, selector))
        if not triggers:
            extra = self.driver.execute_script(
                "var inp = document.querySelector(\"input[placeholder*='Type and press enter' i]\");"
                "if (!inp) return [];"
                "var root = inp.closest('.card, .container-fluid, main') || document.body;"
                "return Array.from(root.querySelectorAll('button, a, span.anticon')).filter(function(el) {"
                "  return el.getClientRects().length > 0;"
                "});"
            ) or []
            triggers.extend(extra)
        if mode == "backend":
            # Prefer #three-dot / dropdown triggers first for backend queued downloads
            triggers.sort(
                key=lambda el: 0
                if "dropdown" in (el.get_attribute("data-toggle") or "")
                or bool(self.driver.execute_script("return !!arguments[0].closest('#three-dot');", el))
                else 1
            )
        return triggers

    def has_export_action(self, action: str) -> bool:
        """Return True if ``action`` exists directly on toolbar or in export menus without slow probing."""
        key = action.casefold()
        if self._find_export_item(key) is not None:
            return True
        # Fast DOM check: inspect hidden dropdown menu items before clicking any trigger
        in_dom = bool(
            self.driver.execute_script(
                "var key = arguments[0], sels = arguments[1];"
                "for (var i = 0; i < sels.length; i++) {"
                "  if (document.querySelector(sels[i])) return true;"
                "}"
                "var items = document.querySelectorAll('.dropdown-menu a, .dropdown-menu li, .dt-button-collection a, .dt-button-collection button');"
                "for (var j = 0; j < items.length; j++) {"
                "  var t = (items[j].textContent || items[j].getAttribute('title') || '').toLowerCase();"
                "  if (t.indexOf(key) !== -1) return true;"
                "}"
                "return false;",
                key,
                list(self.EXPORT_ACTION_SELECTORS.get(key, ())),
            )
        )
        if not in_dom:
            return False
        for trigger in self._export_dropdown_triggers()[:2]:
            self.dismiss_transient_banners()
            try:
                self.click(trigger)
                found = self.fast_wait(1.2).until(lambda _d: self._find_export_item(key) or False)
                if found:
                    self.driver.find_element(By.TAG_NAME, "body").send_keys(Keys.ESCAPE)
                    return True
            except Exception:
                continue
        return False

    def click_action(self, action: str, mode: str = "auto", *, select_row: bool = False):
        if select_row:
            self.select_first_row_if_selectable()
        key = action.casefold()

        # In backend mode, try opening the #three-dot / download menu first if present
        if mode == "backend" and key in {"csv", "excel"}:
            for trigger in self._export_dropdown_triggers(mode="backend"):
                self.dismiss_transient_banners()
                try:
                    self.click(trigger)
                    target = self.fast_wait(2.5).until(
                        lambda _d: self._find_export_item(key, mode="backend") or False
                    )
                    if target:
                        self.click(target)
                        return target
                except Exception:
                    continue

        target = self._find_export_item(key, mode=mode)
        if target is not None:
            self.click(target)
            return target

        if key in {"copy", "csv", "excel", "print"}:
            for trigger in self._export_dropdown_triggers(mode=mode):
                self.dismiss_transient_banners()
                try:
                    self.click(trigger)
                    target = self.fast_wait(2.5).until(
                        lambda _d: self._find_export_item(key, mode=mode) or False
                    )
                    if target:
                        self.click(target)
                        return target
                except Exception:
                    continue

        raise LookupError(f"The '{action}' export/download control was not found.")

    def _has_queued_download_notice(self) -> bool:
        text_low = (
            self.driver.execute_script(
                "var parts = [];"
                "document.querySelectorAll('[data-notify], .growl-animated, .swal2-popup, .toast, .alert, .ant-message').forEach(function(el) {"
                "  if (el.getClientRects().length) parts.push(el.textContent || '');"
                "});"
                "return (parts.join(' ') + ' ' + (document.body ? (document.body.innerText || '').slice(0, 1200) : '')).toLowerCase();"
            )
            or ""
        )
        return any(w in text_low for w in self.QUEUED_NOTICE_WORDS)

    def wait_for_download(
        self,
        directory: Path,
        before: set[str],
        extension: str,
        timeout: float = 25,
        allow_queued: bool = False,
    ) -> Path | None:
        """
        Wait until a downloaded report file appears in ``directory`` (or OS Downloads fallback).
        When ``allow_queued=True``, returns ``None`` immediately if a Requested Downloads notice appears.
        """
        user_downloads = Path.home() / "Downloads"
        user_before: set[str] | None = None
        ext_low = extension.lower()
        valid_exts = {".csv"} if ext_low == ".csv" else (
            {".xlsx", ".xls"} if ext_low in {".xlsx", ".xls"} else {ext_low, ".zip"}
        )
        started = time.time()

        def _check_ready(_driver):
            nonlocal user_before
            in_progress = list(directory.glob("*.crdownload")) or list(directory.glob("*.tmp"))
            if not in_progress:
                candidates = [
                    p for p in directory.glob("*")
                    if p.is_file() and p.name not in before and p.suffix.lower() in valid_exts
                ]
                if candidates:
                    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                    return candidates[0]

            if allow_queued and self._has_queued_download_notice():
                return "QUEUED"

            # Only scan ~/Downloads periodically as a fallback if dedicated DOWNLOAD_DIR is empty
            if not in_progress and (time.time() - started) > 1.5 and user_downloads.is_dir():
                if user_before is None:
                    user_before = {
                        p.name for p in user_downloads.glob("*")
                        if p.is_file() and (time.time() - p.stat().st_mtime) < 60
                    }
                sys_candidates = [
                    p for p in user_downloads.glob("*")
                    if p.is_file()
                    and p.name not in user_before
                    and not p.name.endswith((".crdownload", ".tmp"))
                    and p.suffix.lower() in valid_exts
                    and p.stat().st_mtime >= started - 1.0
                ]
                if sys_candidates:
                    sys_candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                    return sys_candidates[0]

            return False

        try:
            result = WebDriverWait(
                self.driver,
                timeout,
                poll_frequency=max(POLL_INTERVAL, 0.2),
                ignored_exceptions=(StaleElementReferenceException,),
            ).until(_check_ready)
            return None if result == "QUEUED" else result
        except TimeoutException as exc:
            raise TimeoutError(
                f"No new {extension} report download appeared in {directory} within {timeout} seconds."
            ) from exc
