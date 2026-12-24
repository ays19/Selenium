"""Page Object for User Management: Users & User Approval Requests panels (fast atomic-JS POM)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
import time

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from report.pages.base_page import POLL_INTERVAL, BasePage


class FeatureDisabledError(RuntimeError):
    """Raised when a configurable server feature (e.g. User Maker-Checker) is turned off."""


class UserManagementPage(BasePage):
    # Sidebar / Panel links
    USERS_PANEL_LINK = (
        By.XPATH,
        "//a[contains(@href, '/admin/user/list') or normalize-space(.)='Users']",
    )
    APPROVAL_PANEL_LINK = (
        By.XPATH,
        "//a[contains(@href, 'user-creation-requests') or contains(@href, 'approval') or contains(normalize-space(.), 'User Approval Request')]",
    )
    PAGE_HEADER = (By.CSS_SELECTOR, "h4.table_header, .table_header")

    # DataTable v1 controls (matches Robo2mation v6 DOM)
    TABLE_BODY_ROWS = (By.CSS_SELECTOR, "table.dataTable tbody tr")
    TABLE_HEADERS_SELECTOR = ".dataTables_scrollHead thead th, table.dataTable thead th"
    TABLE_SEARCH_INPUT = (
        By.CSS_SELECTOR,
        "input.search_in_table, input[placeholder*='Type and press enter' i]",
    )
    DESELECT_ROW_BTN = (By.CSS_SELECTOR, "a.deselect-row")
    COLUMN_TOGGLE_BTN = (
        By.CSS_SELECTOR,
        ".datatable-customize-columns-toggle-btn a, a[title='Toggle Columns']",
    )
    COLUMN_TOGGLE_ITEMS = (By.CSS_SELECTOR, ".data-table-column-toggle-list a.buttons-columnVisibility")
    DOWNLOAD_BTN = (
        By.CSS_SELECTOR,
        ".datatable-customize-download-btn a, a[title='Download']",
    )
    FILTER_TOGGLE_BTN = (By.CSS_SELECTOR, "#filterToggle a, #filterToggle, a[title='Filter']")
    FILTER_DRAWER = (By.CSS_SELECTOR, "#filterActionItems")

    # Action toolbar / modal controls
    ADD_USER_BTN = (
        By.CSS_SELECTOR,
        "#add_user_request_button, i[title='Add User Request'], "
        "a[title*='Add User' i], button[title*='Add User' i], #add_user_btn, a[href*='create']",
    )
    ACTION_BUTTONS_SELECTOR = (
        ".datatable-top-items ul.actions a, .datatable-top-items ul.actions button, "
        ".activity-icons a, .activity-icons button, .dropdown-menu a, .dropdown-menu button, "
        ".action-bar a, .action-bar button, .selected-actions a, .selected-actions button, "
        "a[id$='_button'], button[id$='_button']"
    )
    SUCCESS_TOAST_SELECTOR = (
        ".toast-success, .toast-message, .alert-success, .alert-info, "
        ".alert[data-notify='container']:not(.alert-danger), "
        "[data-growl='container']:not(.alert-danger), .growl-animated:not(.alert-danger), "
        ".sweet-alert, .swal2-popup, .notify-msg"
    )
    ERROR_TOAST_SELECTOR = (
        ".alert-danger, .toast-error, .text-danger, .help-block, .errorlist, .invalid-feedback"
    )
    ERROR_TEXT_KEYWORDS = (
        "error:",
        "already exists",
        "already taken",
        "failed",
        "invalid",
        "cannot ",
        "can't ",
        "not allowed",
        "permission denied",
        "required field",
    )
    QUEUED_NOTICE_WORDS = (
        "requested_downloads",
        "requested downloads",
        "requested download",
        "download link",
        "generating",
    )

    # Add User / User Approval Request form controls
    FIRST_NAME_INPUT = (By.NAME, "first_name")
    LAST_NAME_INPUT = (By.NAME, "last_name")
    USERNAME_INPUT = (By.NAME, "username")
    EMAIL_INPUT = (By.NAME, "email")
    PASSWORD_INPUT = (By.ID, "password")
    CONFIRM_PASSWORD_INPUT = (By.ID, "cfrm_password")
    COMMENT_INPUT = (By.ID, "comment")
    ROLE_SELECT = (By.ID, "role_select")
    STATUS_SELECT = (By.CSS_SELECTOR, "select[name='status'], select#status, select[id*='status']")
    ADD_USER_SUBMIT_BTN = (By.ID, "add_user_submit_button")
    POSITION_INPUT = (By.NAME, "position")
    EDIT_USER_BTN = (By.ID, "edit_button")
    EDIT_USER_SUBMIT_BTN = (By.ID, "edit_user_submit")
    APPROVE_REQUEST_BTN = (By.ID, "user_approve_button")
    REJECT_REQUEST_BTN = (By.ID, "user_reject_button")
    USER_ACTION_MODAL = (By.ID, "userActionModal")
    USER_ACTION_COMMENT = (By.ID, "user_action_comment")
    USER_ACTION_CONFIRM_BTN = (By.ID, "userActionConfirmBtn")

    def open(self, base_url: str, route: str) -> None:
        self.safe_get(f"{base_url.rstrip('/')}/{route.lstrip('/')}")
        self.wait_for_page_load()
        self.wait_for_ajax_idle(timeout=10)
        route_low = route.casefold()
        if "user-creation-requests" in route_low or "approval" in route_low:
            body_low = self.body_text().casefold()
            has_table_or_header = bool(
                self.visible_elements(*self.PAGE_HEADER)
                or self.visible_elements(*self.TABLE_SEARCH_INPUT)
                or self.visible_elements(*self.ADD_USER_BTN)
            )
            if not has_table_or_header and "please select your desired menu" in body_low:
                raise FeatureDisabledError(
                    f"User Approval Requests feature is disabled on the server "
                    f"(route '{route}' rendered 'Please select your desired menu'). "
                    f"Enable User Maker-Checker / User Approval in ECM V6 server settings."
                )

    def assert_panels_visible(self, base_url: str = "", approval_route: str = "/admin/user/user-creation-requests/") -> None:
        users_links = self.visible_elements(*self.USERS_PANEL_LINK)
        approval_links = self.visible_elements(*self.APPROVAL_PANEL_LINK)
        if users_links and approval_links:
            return
        if users_links and not approval_links and base_url:
            cur_url = self.driver.current_url
            try:
                self.open(base_url, approval_route)
            except FeatureDisabledError:
                raise
            finally:
                try:
                    self.safe_get(cur_url)
                    self.wait_for_page_load()
                except WebDriverException:
                    pass
        raise AssertionError(
            f"Expected both 'Users' and 'User Approval Requests' panels to be visible. "
            f"Found visible users={len(users_links)}, approval={len(approval_links)}."
        )

    def page_header_text(self, timeout: float = 10) -> str:
        def _visible_header(_d):
            for el in self.visible_elements(*self.PAGE_HEADER):
                text = (el.text or "").strip()
                if text:
                    return text
            return False

        try:
            return str(self.fast_wait(timeout).until(_visible_header))
        except TimeoutException:
            return ""

    def assert_page_header_contains(self, expected: str, timeout: float = 10) -> str:
        header = self.page_header_text(timeout=timeout)
        if expected.casefold() not in header.casefold():
            raise AssertionError(
                f"Expected page header containing '{expected}', but got '{header}' "
                f"(URL: {self.driver.current_url})."
            )
        return header

    def open_approval_requests_panel(self) -> None:
        links = self.visible_elements(*self.APPROVAL_PANEL_LINK)
        if not links:
            raise AssertionError("Visible 'User Approval Requests' panel link not found.")
        self.click(links[0])
        self.wait_for_page_load()
        self.fast_wait(12).until(
            lambda _d: any(
                "user approval request" in (el.text or "").strip().casefold()
                for el in self.visible_elements(*self.PAGE_HEADER)
            )
        )
        self.wait_for_ajax_idle(timeout=10)

    def visible_rows(self, timeout: float = 10) -> list:
        def _has_rows(_d):
            rows = self.visible_elements(*self.TABLE_BODY_ROWS)
            return rows if rows else False

        try:
            return self.fast_wait(timeout).until(_has_rows)
        except TimeoutException:
            return []

    def assert_table_has_rows(self, panel_name: str, timeout: float = 12) -> list:
        rows = self.visible_rows(timeout=timeout)
        if not rows:
            raise AssertionError(
                f"Expected '{panel_name}' table to display rows, but none loaded "
                f"(URL: {self.driver.current_url})."
            )
        return rows

    def read_visible_rows_text(self, limit: int = 50) -> list[str]:
        """Return text of up to ``limit`` non-empty table body rows in one JS round-trip."""
        return (
            self.driver.execute_script(
                "var limit = arguments[0], out = [];"
                "var trs = document.querySelectorAll('table.dataTable tbody tr');"
                "for (var i = 0; i < trs.length && out.length < limit; i++) {"
                "  if (!trs[i].getClientRects().length) continue;"
                "  if (trs[i].querySelector('td.dataTables_empty')) continue;"
                "  var txt = (trs[i].textContent || '').replace(/\\s+/g, ' ').trim();"
                "  if (txt) out.push(txt);"
                "}"
                "return out;",
                limit,
            )
            or []
        )

    def read_table_headers_and_rows(self, limit: int = 35) -> tuple[list[str], list[list[str]]]:
        """Read visible leaf table headers and cell arrays in one atomic JS call."""
        data = self.driver.execute_script(
            "var limit = arguments[0];"
            "function isVis(el) {"
            "  if (!el || !el.getClientRects().length) return false;"
            "  var st = window.getComputedStyle(el);"
            "  return st.visibility !== 'hidden' && st.display !== 'none';"
            "}"
            "var tbl = document.querySelector('table.dataTable');"
            "if (!tbl) return {headers: [], rows: []};"
            "var headRoot = (tbl.closest('.dataTables_wrapper') || document).querySelector('.dataTables_scrollHead thead') || tbl.querySelector('thead');"
            "var headers = [];"
            "if (headRoot) {"
            "  var hTrs = headRoot.querySelectorAll('tr');"
            "  var lastTr = hTrs.length ? hTrs[hTrs.length - 1] : null;"
            "  if (lastTr) {"
            "    Array.from(lastTr.querySelectorAll('th')).forEach(function(th) {"
            "      if (isVis(th)) headers.push((th.textContent || '').replace(/\\s+/g, ' ').trim());"
            "    });"
            "  }"
            "}"
            "var rows = [];"
            "var trs = tbl.querySelectorAll('tbody tr');"
            "for (var i = 0; i < trs.length && rows.length < limit; i++) {"
            "  if (!isVis(trs[i]) || trs[i].querySelector('td.dataTables_empty')) continue;"
            "  var cells = [];"
            "  Array.from(trs[i].querySelectorAll('td')).forEach(function(td) {"
            "    if (isVis(td)) cells.push((td.textContent || '').replace(/\\s+/g, ' ').trim());"
            "  });"
            "  if (cells.length) rows.push(cells);"
            "}"
            "return {headers: headers, rows: rows};",
            limit,
        ) or {}
        return list(data.get("headers") or []), list(data.get("rows") or [])

    def discover_searchable_term(self, preferred_headers: tuple[str, ...] = ("username", "user", "name", "email")) -> str:
        """Pick a real multi-character value from the loaded table so Search tests verify real filtering."""
        headers, rows = self.read_table_headers_and_rows(limit=10)
        if not rows:
            raise AssertionError("Cannot discover search term because the table has 0 rows.")
        norm_headers = [self.normalize(h) for h in headers]
        placeholders = {"", "-", "n/a", "none", "null"}

        for pref in preferred_headers:
            col_idx = next((i for i, h in enumerate(norm_headers) if pref in h), None)
            if col_idx is None:
                continue
            for row in rows:
                if col_idx < len(row):
                    val = " ".join((row[col_idx] or "").split()).strip()
                    if len(val) >= 3 and val.casefold() not in placeholders:
                        m = re.search(r"\(([^()]{3,})\)", val)
                        return m.group(1).strip() if m else val

        for row in rows:
            for cell in row:
                val = " ".join((cell or "").split()).strip()
                if len(val) >= 3 and val.casefold() not in placeholders and not val.isdigit():
                    return val
        raise AssertionError(f"Could not find a non-empty searchable cell in visible rows: {rows[:2]}")

    def dismiss_growl_notifications(self) -> None:
        """Instantly dismiss any visible growl/toast banners without blocking when none exist."""
        self.dismiss_transient_banners()
        has_growl = self.driver.execute_script(
            "var els = document.querySelectorAll(\"[data-growl='container'], .growl-animated\");"
            "var found = false;"
            "els.forEach(function(g) {"
            "  if (!g.getClientRects().length) return;"
            "  found = true;"
            "  var c = g.querySelector('.close, [data-growl=\"dismiss\"]');"
            "  if (c) c.click();"
            "});"
            "return found;"
        )
        if has_growl:
            try:
                self.fast_wait(1.5).until(
                    lambda _d: not self.visible_elements(
                        By.CSS_SELECTOR, "[data-growl='container'], .growl-animated"
                    )
                )
            except TimeoutException:
                pass

    def _wait_for_datatable_ready(self, timeout: float = 10) -> None:
        """Wait until page scripts finish and DataTable is initialized."""
        try:
            self.fast_wait(timeout).until(
                lambda d: bool(
                    d.execute_script(
                        "if (document.readyState !== 'complete') return false;"
                        "if (window.jQuery && window.jQuery.active > 0) return false;"
                        "var tbl = document.querySelector('table.dataTable');"
                        "if (!tbl) return true;"
                        "if (window.jQuery && window.jQuery.fn && window.jQuery.fn.dataTable) {"
                        "  return window.jQuery.fn.dataTable.isDataTable(tbl);"
                        "}"
                        "return true;"
                    )
                )
            )
        except TimeoutException:
            pass
        self.wait_for_ajax_idle(timeout=min(timeout, 8))

    def _datatable_info_text(self) -> str:
        return (
            self.driver.execute_script(
                "var el = document.querySelector('.dataTables_info');"
                "return el ? (el.textContent || '').trim() : '';"
            )
            or ""
        )

    def _trigger_search_enter(self, search_box) -> None:
        """Submit the search box via Enter key + jQuery/DOM keyup fallback."""
        search_box.send_keys(Keys.ENTER)
        self.driver.execute_script(
            "var el = arguments[0];"
            "['keydown', 'keypress', 'keyup'].forEach(function(evtName) {"
            "  var ev = new KeyboardEvent(evtName, {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true});"
            "  el.dispatchEvent(ev);"
            "});"
            "if (window.jQuery) {"
            "  var e = window.jQuery.Event('keyup', {which: 13, keyCode: 13});"
            "  window.jQuery(el).trigger(e);"
            "}",
            search_box,
        )

    def deselect_rows(self) -> None:
        """Deselect any selected table rows so the top search/action toolbar is visible."""
        btns = self.visible_elements(*self.DESELECT_ROW_BTN)
        if not btns:
            return
        self.click(btns[0])
        try:
            self.fast_wait(3).until(
                lambda _d: bool(self.visible_elements(*self.TABLE_SEARCH_INPUT))
                or not self.visible_elements(*self.DESELECT_ROW_BTN)
            )
        except TimeoutException:
            pass

    def clear_search(self) -> None:
        """Clear the table search input and wait for the unfiltered rows to reload."""
        self.deselect_rows()
        boxes = self.visible_elements(*self.TABLE_SEARCH_INPUT)
        if not boxes:
            return
        box = boxes[0]
        if not (box.get_attribute("value") or "").strip():
            return
        before_info = self._datatable_info_text()
        box.click()
        box.send_keys(Keys.CONTROL, "a", Keys.BACKSPACE, Keys.ENTER)
        try:
            WebDriverWait(self.driver, 2.0, poll_frequency=0.05).until(
                lambda _d: self._datatable_info_text() != before_info
                or bool(self.driver.execute_script("return !!(window.jQuery && window.jQuery.active > 0);"))
            )
        except TimeoutException:
            self._trigger_search_enter(box)
        self.wait_for_ajax_idle(timeout=8)

    def search_table(self, query: str, *, verify_matches: bool = False) -> list[str]:
        """Search DataTable, wait for AJAX redraw to complete, and optionally assert all visible rows match."""
        self.dismiss_growl_notifications()
        self.deselect_rows()
        self._wait_for_datatable_ready(timeout=10)
        search_box = self.fast_wait(10).until(EC.visibility_of_element_located(self.TABLE_SEARCH_INPUT))
        before_info = self._datatable_info_text()
        before_rows = self.read_visible_rows_text(limit=10)
        self.set_value(search_box, query)
        search_box.send_keys(Keys.ENTER)

        wanted = (query or "").strip().casefold()

        def _started_or_changed(_d) -> bool:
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
            info = self._datatable_info_text()
            if info and before_info and info != before_info:
                return True
            now_rows = self.read_visible_rows_text(limit=10)
            return now_rows != before_rows

        try:
            WebDriverWait(self.driver, 2.0, poll_frequency=0.05).until(_started_or_changed)
        except TimeoutException:
            if wanted:
                search_box = self.fast_wait(5).until(EC.visibility_of_element_located(self.TABLE_SEARCH_INPUT))
                if (search_box.get_attribute("value") or "").strip().casefold() != wanted:
                    self.set_value(search_box, query)
                self._trigger_search_enter(search_box)
        self.wait_for_ajax_idle(timeout=8)

        if not verify_matches or not wanted:
            return self.read_visible_rows_text(limit=25)

        deadline = time.monotonic() + 4.0
        while True:
            rows = self.read_visible_rows_text(limit=25)
            non_matching = [r for r in rows if wanted not in r.casefold()]
            if rows and not non_matching:
                return rows
            if time.monotonic() >= deadline:
                if not rows:
                    raise AssertionError(
                        f"Table search for '{query}' returned 0 rows (URL: {self.driver.current_url})."
                    )
                raise AssertionError(
                    f"Only matching rows should be shown for search '{query}', "
                    f"but found {len(non_matching)} non-matching row(s); first: '{non_matching[0][:120]}'"
                )
            self.wait_for_ajax_idle(timeout=3)
            time.sleep(0.2)

    @staticmethod
    def _parse_cell_date(cell_text: str) -> datetime | None:
        cleaned = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", cell_text or "", flags=re.IGNORECASE)
        patterns = (
            (r"\b([A-Za-z]{3}\s+\d{1,2},?\s+\d{4})\b", ("%b %d %Y", "%b %d, %Y")),
            (r"\b(\d{1,2}-[A-Za-z]{3}-\d{4})\b", ("%d-%b-%Y",)),
            (r"\b(\d{4}-\d{2}-\d{2})\b", ("%Y-%m-%d",)),
            (r"\b(\d{2}-\d{2}-\d{4})\b", ("%d-%m-%Y",)),
        )
        for pattern, formats in patterns:
            m = re.search(pattern, cleaned)
            if not m:
                continue
            token = m.group(1)
            for fmt in formats:
                try:
                    return datetime.strptime(token, fmt)
                except ValueError:
                    continue
        return None

    @classmethod
    def _is_column_sorted(cls, values: list[str], direction: str = "") -> tuple[bool, str]:
        """Verify non-empty visible column values are monotonically sorted in ``direction`` ('asc'|'desc'|'')."""
        placeholders = {"", "-", "n/a", "none", "null"}
        clean = [" ".join((v or "").split()).strip() for v in values]
        non_empty = [v for v in clean if v.casefold() not in placeholders]
        if len(non_empty) < 2 or len({v.casefold() for v in non_empty}) < 2:
            return True, "uniform"

        parsed_dates = [cls._parse_cell_date(v) for v in non_empty]
        if all(d is not None for d in parsed_dates):
            key_sets: list[list] = [[d for d in parsed_dates]]
        else:
            key_sets = []
            try:
                nums = [float(v.replace(",", "")) for v in non_empty]
                key_sets.append(nums)
            except ValueError:
                pass
            key_sets.append([v.casefold() for v in non_empty])
            key_sets.append([re.sub(r"[^a-z0-9]", "", v.casefold()) for v in non_empty])

        wanted_dirs = [direction] if direction in ("asc", "desc") else ["asc", "desc"]
        for keys in key_sets:
            for d in wanted_dirs:
                if d == "asc" and all(keys[i] <= keys[i + 1] for i in range(len(keys) - 1)):
                    return True, "asc"
                if d == "desc" and all(keys[i] >= keys[i + 1] for i in range(len(keys) - 1)):
                    return True, "desc"

        keys0 = key_sets[0]
        check_dir = direction if direction in ("asc", "desc") else "asc"
        for i in range(len(keys0) - 1):
            bad = (keys0[i] > keys0[i + 1]) if check_dir == "asc" else (keys0[i] < keys0[i + 1])
            if bad:
                return False, f"'{non_empty[i]}' appeared before '{non_empty[i + 1]}' (expected {check_dir})"
        return False, f"not sorted ({check_dir})"

    def sort_first_sortable_column(self) -> str:
        """Click a multi-valued sortable header and assert header sort state + visible row order."""
        self.deselect_rows()
        self._wait_for_datatable_ready(timeout=10)
        candidates = self.driver.execute_script(
            "var ths = document.querySelectorAll(arguments[0]);"
            "var out = [], seen = {};"
            "for (var i = 0; i < ths.length; i++) {"
            "  var h = ths[i];"
            "  if (!h.getClientRects().length) continue;"
            "  var st = window.getComputedStyle(h);"
            "  if (st.visibility === 'hidden' || st.display === 'none') continue;"
            "  var cls = h.className || '';"
            "  var txt = (h.textContent || '').replace(/\\s+/g, ' ').trim();"
            "  if (txt && !seen[txt] && cls.indexOf('sorting') !== -1 && cls.indexOf('sorting_disabled') === -1) {"
            "    seen[txt] = true;"
            "    out.push(h);"
            "  }"
            "}"
            "return out;",
            self.TABLE_HEADERS_SELECTOR,
        ) or []
        if not candidates:
            raise LookupError("No sortable column headers found in the table.")

        headers, rows_before = self.read_table_headers_and_rows(limit=20)
        norm_headers = [self.normalize(h) for h in headers]
        placeholders = {"", "-", "n/a", "none", "null"}

        target = candidates[0]
        target_col_idx = 0
        for h in candidates:
            lbl_norm = self.normalize(h.text or "")
            idx = next((i for i, nh in enumerate(norm_headers) if nh == lbl_norm), None)
            if idx is None:
                continue
            distinct = {
                " ".join((r[idx] or "").split()).strip().casefold()
                for r in rows_before
                if idx < len(r) and " ".join((r[idx] or "").split()).strip().casefold() not in placeholders
            }
            if len(distinct) >= 2:
                target = h
                target_col_idx = idx
                break
        else:
            lbl_norm = self.normalize(target.text or "")
            target_col_idx = next((i for i, nh in enumerate(norm_headers) if nh == lbl_norm), 0)

        label = " ".join((target.text or "").split()).strip()
        col_before = [r[target_col_idx] for r in rows_before if target_col_idx < len(r)]
        header_before = f"{target.get_attribute('class') or ''}|{target.get_attribute('aria-sort') or ''}"

        self.click(target)
        self.wait_for_ajax_idle(timeout=8)

        def _sort_changed(_d) -> bool:
            try:
                header_now = f"{target.get_attribute('class') or ''}|{target.get_attribute('aria-sort') or ''}"
                if header_now != header_before:
                    return True
            except StaleElementReferenceException:
                return True
            _h, rows_now = self.read_table_headers_and_rows(limit=20)
            col_now = [r[target_col_idx] for r in rows_now if target_col_idx < len(r)]
            return bool(col_now and col_now != col_before)

        try:
            self.fast_wait(4).until(_sort_changed)
        except TimeoutException as exc:
            if len(set(col_before)) > 1:
                raise AssertionError(
                    f"Clicking sortable column '{label}' did not toggle sort state or reorder rows."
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

        _h_after, rows_after = self.read_table_headers_and_rows(limit=20)
        col_after = [r[target_col_idx] for r in rows_after if target_col_idx < len(r)]
        ok, detail = self._is_column_sorted(col_after, direction=direction)
        if not ok:
            raise AssertionError(
                f"Column '{label}' header toggled ({direction or 'unknown'}), "
                f"but visible rows are NOT sorted: {detail}."
            )
        return label

    def test_column_toggle(self) -> str:
        """Toggle a column OFF and back ON, asserting the column header actually hides and reappears."""
        self.deselect_rows()
        headers_before, _ = self.read_table_headers_and_rows(limit=1)
        toggle = self.fast_wait(10).until(EC.element_to_be_clickable(self.COLUMN_TOGGLE_BTN))
        self.click(toggle)
        items = self.fast_wait(5).until(
            lambda _d: self.visible_elements(*self.COLUMN_TOGGLE_ITEMS) or False
        )
        if not items:
            raise LookupError("Column toggle menu opened, but no column visibility items were found.")

        target_item = items[-1]
        col_label = " ".join((target_item.text or "").split()).strip()
        col_norm = self.normalize(col_label)

        # Hide column
        self.click(target_item)
        try:
            self.fast_wait(4).until(
                lambda _d: (
                    len(self.read_table_headers_and_rows(limit=1)[0]) < len(headers_before)
                    or (col_norm and all(self.normalize(h) != col_norm for h in self.read_table_headers_and_rows(limit=1)[0]))
                )
            )
        except TimeoutException as exc:
            raise AssertionError(
                f"Toggling column '{col_label}' OFF did not hide it from the table headers ({headers_before})."
            ) from exc

        # Restore column
        refreshed_items = self.visible_elements(*self.COLUMN_TOGGLE_ITEMS) or [target_item]
        restore_item = next(
            (it for it in refreshed_items if self.normalize(it.text or "") == col_norm),
            refreshed_items[-1],
        )
        self.click(restore_item)
        try:
            self.fast_wait(4).until(
                lambda _d: len(self.read_table_headers_and_rows(limit=1)[0]) >= len(headers_before)
            )
        except TimeoutException as exc:
            raise AssertionError(
                f"Toggling column '{col_label}' back ON did not restore the table headers."
            ) from exc

        self.click(toggle)
        return col_label or "last column"

    def open_filter_drawer(self) -> int:
        """Open #filterToggle drawer and verify at least one filter control is rendered inside."""
        toggles = self.visible_elements(*self.FILTER_TOGGLE_BTN)
        if not toggles:
            raise LookupError("Filter toggle button (#filterToggle) was not found.")
        drawer = self.driver.find_elements(*self.FILTER_DRAWER)
        if not drawer or "close" in (drawer[0].get_attribute("class") or ""):
            self.click(toggles[0])
            try:
                self.fast_wait(4).until(
                    lambda _d: any(
                        "close" not in (el.get_attribute("class") or "").split()
                        for el in self.driver.find_elements(*self.FILTER_DRAWER)
                    )
                )
            except TimeoutException:
                pass
        controls = self.visible_elements(
            By.CSS_SELECTOR,
            "#filterActionItems button.dropdown-toggle, #filterActionItems input, #filterActionItems select",
        )
        if not controls:
            raise AssertionError("Filter drawer opened, but no visible filter controls were found.")
        return len(controls)

    def apply_approval_filter(self) -> str:
        """Open filter drawer, apply a real non-placeholder filter option, verify rows match, and reset."""
        control_count = self.open_filter_drawer()
        selects = self.driver.find_elements(By.CSS_SELECTOR, "#filterActionItems select")
        if not selects:
            raise AssertionError(
                f"Filter drawer opened ({control_count} controls), but no <select> filter was found to verify."
            )

        before_rows = self.read_visible_rows_text(limit=20)
        before_info = self._datatable_info_text()

        applied_desc = ""
        for sel in selects:
            opts = self.driver.execute_script(
                "var sel = arguments[0];"
                "return Array.from(sel.options || []).map(function(o, idx) {"
                "  return {idx: idx, val: (o.value || '').trim(), text: (o.textContent || '').replace(/\\s+/g, ' ').trim()};"
                "});",
                sel,
            ) or []
            default_opt = next((o for o in opts if not o["val"] or o["text"].casefold().startswith("all")), opts[0] if opts else None)
            real_opts = [
                o for o in opts
                if o["val"] and o["text"] and not o["text"].casefold().startswith("all")
            ]
            if not real_opts:
                continue

            # Prefer an option whose label already exists in visible rows so we verify non-empty filtered output
            blob = " ".join(before_rows).casefold()
            ordered_opts = sorted(
                real_opts,
                key=lambda o: 0 if o["text"].casefold() in blob else 1,
            )

            for opt in ordered_opts[:4]:
                self.driver.execute_script(
                    "var sel = arguments[0], val = arguments[1];"
                    "if (window.jQuery && window.jQuery.fn && window.jQuery.fn.selectpicker) {"
                    "  window.jQuery(sel).selectpicker('val', val).trigger('change');"
                    "} else {"
                    "  sel.value = val;"
                    "  sel.dispatchEvent(new Event('change', {bubbles: true}));"
                    "  if (window.jQuery) window.jQuery(sel).trigger('change');"
                    "}",
                    sel,
                    opt["val"],
                )
                self.wait_for_ajax_idle(timeout=8)
                time.sleep(0.25)
                after_rows = self.read_visible_rows_text(limit=20)
                after_info = self._datatable_info_text()
                if after_rows:
                    tok = opt["text"].casefold()
                    mismatched = [r for r in after_rows if tok not in r.casefold()]
                    if not mismatched:
                        applied_desc = f"{opt['text']} ({len(after_rows)} matching row(s))"
                        break

            # Reset filter back to default so subsequent actions (Download) see full dataset
            if default_opt is not None:
                self.driver.execute_script(
                    "var sel = arguments[0], val = arguments[1];"
                    "if (window.jQuery && window.jQuery.fn && window.jQuery.fn.selectpicker) {"
                    "  window.jQuery(sel).selectpicker('val', val).trigger('change');"
                    "} else {"
                    "  sel.value = val;"
                    "  sel.dispatchEvent(new Event('change', {bubbles: true}));"
                    "  if (window.jQuery) window.jQuery(sel).trigger('change');"
                    "}",
                    sel,
                    default_opt["val"],
                )
                self.wait_for_ajax_idle(timeout=8)
            if applied_desc:
                break

        if not applied_desc:
            raise AssertionError(
                f"Filter drawer opened ({control_count} controls), but applying filter options did not filter table rows."
            )
        return applied_desc

    def _has_queued_notice(self) -> bool:
        txt = (
            self.driver.execute_script(
                "var parts = [];"
                "document.querySelectorAll(arguments[0]).forEach(function(el) {"
                "  if (el.getClientRects().length) parts.push(el.textContent || '');"
                "});"
                "return parts.join(' ').toLowerCase();",
                self.SUCCESS_TOAST_SELECTOR,
            )
            or ""
        )
        return any(w in txt for w in self.QUEUED_NOTICE_WORDS)

    def download_export(self, action: str, download_folder: Path, timeout: int = 20) -> str:
        """Click Copy/CSV/Excel export, verify real clipboard/file bytes, and clean temp files."""
        download_folder.mkdir(parents=True, exist_ok=True)
        before = {p.name for p in download_folder.glob("*") if p.is_file()}
        key = action.casefold()

        self.dismiss_growl_notifications()
        self.deselect_rows()

        if key == "copy":
            self.driver.execute_script(
                "window.__cfgCopyDetected = false;"
                "if (!window.__cfgOrigExecCmd) { window.__cfgOrigExecCmd = document.execCommand.bind(document); }"
                "document.execCommand = function(cmd) {"
                "  if (String(cmd || '').toLowerCase() === 'copy') window.__cfgCopyDetected = true;"
                "  return window.__cfgOrigExecCmd.apply(document, arguments);"
                "};"
                "if (navigator.clipboard && navigator.clipboard.writeText && !navigator.clipboard.__cfgWrapped) {"
                "  var _origWrite = navigator.clipboard.writeText.bind(navigator.clipboard);"
                "  navigator.clipboard.writeText = function() {"
                "    window.__cfgCopyDetected = true;"
                "    return _origWrite.apply(navigator.clipboard, arguments);"
                "  };"
                "  navigator.clipboard.__cfgWrapped = true;"
                "}"
            )

        trigger = self.fast_wait(10).until(EC.element_to_be_clickable(self.DOWNLOAD_BTN))
        self.click(trigger)

        btn = self.fast_wait(5).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, f".data-table-btn-list .buttons-{key}"))
        )
        self.click(btn)

        if key == "copy":
            try:
                self.fast_wait(4).until(
                    lambda d: bool(
                        d.execute_script(
                            "if (window.__cfgCopyDetected) return true;"
                            "var info = document.querySelector('#datatables_buttons_info, .dt-button-info');"
                            "if (info && info.getClientRects().length) return true;"
                            "var toasts = document.querySelectorAll('[data-notify], .toast, .alert, .growl-animated');"
                            "for (var i = 0; i < toasts.length; i++) {"
                            "  if (!toasts[i].getClientRects().length) continue;"
                            "  var t = (toasts[i].textContent || '').toLowerCase();"
                            "  if (t.indexOf('copi') !== -1 || t.indexOf('clipboard') !== -1) return true;"
                            "}"
                            "return false;"
                        )
                    )
                )
            except TimeoutException as exc:
                raise AssertionError(
                    "Clicking 'Copy' did not invoke clipboard copy or display a copy confirmation."
                ) from exc
            return "Copy (verified)"

        def _done(_d):
            if not list(download_folder.glob("*.crdownload")) and not list(download_folder.glob("*.tmp")):
                new_files = [
                    p for p in download_folder.glob("*")
                    if p.is_file() and p.name not in before
                ]
                if new_files:
                    new_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                    return new_files[0]
            if self._has_queued_notice():
                return "QUEUED"
            return False

        try:
            res = WebDriverWait(self.driver, timeout, poll_frequency=max(POLL_INTERVAL, 0.2)).until(_done)
        except TimeoutException as exc:
            raise TimeoutError(
                f"Expected '{action}' export file was not downloaded within {timeout}s."
            ) from exc

        if res == "QUEUED":
            return f"{action} (queued in Requested Downloads)"

        file_path: Path = res
        deadline = time.monotonic() + 3.0
        size = 0
        while True:
            if file_path.is_file():
                size = file_path.stat().st_size
                if size > 0:
                    break
            if time.monotonic() >= deadline:
                break
            time.sleep(0.1)

        name = file_path.name
        if size <= 0:
            raise AssertionError(f"Downloaded export file '{name}' was empty (0 bytes).")
        ext = file_path.suffix.lower()
        if ext == ".xlsx":
            with open(file_path, "rb") as fh:
                if fh.read(2) != b"PK":
                    raise AssertionError(f"Downloaded Excel file '{name}' is not a valid .xlsx archive.")
        elif ext == ".csv":
            with open(file_path, "rb") as fh:
                if not fh.read(512).strip():
                    raise AssertionError(f"Downloaded CSV file '{name}' contains only whitespace.")
        try:
            file_path.unlink(missing_ok=True)
        except OSError:
            pass
        return f"{name} ({size} B)"

    def _is_row_selected(self) -> bool:
        """Return True when a DataTable row is actually selected and its action bar is active."""
        return bool(
            self.driver.execute_script(
                "var d = document.querySelector('a.deselect-row');"
                "if (d && d.getClientRects().length) return true;"
                "var bar = document.querySelector('.datatable-activity-icons.toggled');"
                "if (bar && bar.getClientRects().length) return true;"
                "return document.querySelector('table.dataTable tbody tr.selected') !== null;"
            )
        )

    def _click_table_row(self, target_row) -> None:
        checkboxes = target_row.find_elements(By.CSS_SELECTOR, "input[type='checkbox'], td.select-checkbox")
        cells = target_row.find_elements(By.TAG_NAME, "td")
        click_targets = []
        if checkboxes:
            click_targets.append(checkboxes[0])
        if cells:
            click_targets.append(cells[0])
            if len(cells) > 1:
                click_targets.append(cells[1])
        click_targets.append(target_row)

        for target_el in click_targets:
            try:
                if not (target_el.is_displayed() and target_el.is_enabled()):
                    continue
                self.driver.execute_script(
                    "arguments[0].scrollIntoView({block:'center', inline:'nearest'});", target_el
                )
                try:
                    target_el.click()
                except (ElementClickInterceptedException, ElementNotInteractableException):
                    self.dismiss_growl_notifications()
                    try:
                        target_el.click()
                    except (ElementClickInterceptedException, ElementNotInteractableException):
                        self.driver.execute_script("arguments[0].click();", target_el)

                try:
                    self.fast_wait(2).until(lambda _d: self._is_row_selected())
                    return
                except TimeoutException:
                    continue
            except StaleElementReferenceException:
                raise

        # Final fallback: trigger DataTables Select API directly if present
        try:
            self.driver.execute_script(
                "var tr = arguments[0];"
                "if (window.jQuery && window.jQuery.fn && window.jQuery.fn.dataTable) {"
                "  var tbl = tr.closest('table');"
                "  if (tbl && window.jQuery.fn.dataTable.isDataTable(tbl)) {"
                "    var dt = window.jQuery(tbl).DataTable();"
                "    if (dt.row && dt.row(tr).select) dt.row(tr).select();"
                "  }"
                "}",
                target_row,
            )
            self.fast_wait(1.5).until(lambda _d: self._is_row_selected())
            return
        except TimeoutException:
            pass

        raise AssertionError(
            "Clicked table row, but row selection did not activate (no selected row / action bar appeared)."
        )

    def select_row_by_text(self, match_text: str = "") -> str:
        """Select the first visible row matching ``match_text`` and return its normalized text."""
        self._wait_for_datatable_ready(timeout=10)
        for attempt in range(3):
            try:
                rows = self.visible_rows(timeout=10)
                if not rows:
                    raise AssertionError("No visible rows found to select.")
                target_row = rows[0]
                if match_text:
                    matched = next(
                        (r for r in rows if match_text.casefold() in (r.text or "").casefold()),
                        None,
                    )
                    if matched is None:
                        raise LookupError(f"Row containing '{match_text}' was not found in the table.")
                    target_row = matched
                row_text = " ".join((target_row.text or "").split())
                self._click_table_row(target_row)
                return row_text
            except StaleElementReferenceException:
                if attempt == 2:
                    raise
        raise AssertionError("Unable to select table row due to DOM refresh.")

    def select_pending_row_for(self, match_text: str = "", require_update: bool = False) -> str:
        """Select a row whose status is Pending (and optionally matches ``match_text`` / 'update')."""
        self._wait_for_datatable_ready(timeout=10)
        for attempt in range(3):
            try:
                rows = self.visible_rows(timeout=10)
                if not rows:
                    raise LookupError("No visible rows found in User Approval Requests.")
                needle = match_text.strip().casefold()
                for row in rows:
                    txt_cf = (row.text or "").casefold()
                    if "pending" not in txt_cf:
                        continue
                    if require_update and "update" not in txt_cf:
                        continue
                    if needle and needle != "pending" and needle not in txt_cf:
                        continue
                    row_text = " ".join((row.text or "").split())
                    self._click_table_row(row)
                    return row_text
                raise LookupError(
                    f"No Pending{' Update' if require_update else ''} row matching '{match_text or '*'}' was found."
                )
            except StaleElementReferenceException:
                if attempt == 2:
                    raise
        raise LookupError("Unable to select pending row due to DOM refresh.")

    def visible_row_action_labels(self) -> list[str]:
        """Collect all visible toolbar/row action labels in a single atomic JS query."""
        return (
            self.driver.execute_script(
                "var seen = {}, out = [];"
                "document.querySelectorAll(arguments[0]).forEach(function(el) {"
                "  if (!el.getClientRects().length) return;"
                "  var st = window.getComputedStyle(el);"
                "  if (st.visibility === 'hidden' || st.display === 'none') return;"
                "  var lbl = (el.getAttribute('title') || el.getAttribute('data-original-title') || '').trim();"
                "  if (!lbl) {"
                "    var icons = el.querySelectorAll('i');"
                "    for (var i = 0; i < icons.length; i++) {"
                "      var il = (icons[i].getAttribute('title') || icons[i].getAttribute('data-original-title') || '').trim();"
                "      if (il) { lbl = il; break; }"
                "    }"
                "  }"
                "  lbl = lbl || (el.textContent || '').replace(/\\s+/g, ' ').trim();"
                "  if (lbl && !seen[lbl]) { seen[lbl] = true; out.push(lbl); }"
                "});"
                "return out;",
                self.ACTION_BUTTONS_SELECTOR,
            )
            or []
        )

    @staticmethod
    def _action_matches(required: str, actual: str) -> bool:
        """Exact normalized action label match (prevents 'Block User' matching 'Unblock User')."""
        req = " ".join((required or "").split()).casefold()
        act = " ".join((actual or "").split()).casefold()
        if not req or not act:
            return False
        if req == act:
            return True
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(req)}(?![a-z0-9])", act))

    def assert_row_actions_present(self, expected_actions: list[str]) -> list[str]:
        available = self.visible_row_action_labels()
        missing = [
            req for req in expected_actions
            if not any(self._action_matches(req, a) for a in available)
        ]
        if missing:
            raise AssertionError(
                f"Missing expected row actions: {missing}. Visible actions: {available}"
            )
        return available

    def assert_row_actions_absent(self, forbidden_actions: list[str]) -> None:
        """Verify forbidden role actions are NOT exposed (separation-of-duties / negative RBAC check)."""
        available = self.visible_row_action_labels()
        leaked = [
            act for act in forbidden_actions
            if any(self._action_matches(act, a) for a in available)
        ]
        if leaked:
            raise AssertionError(
                f"Separation-of-duties violation: forbidden action(s) {leaked} were visible. "
                f"All visible actions: {available}"
            )

    def click_row_action(self, action_name: str) -> None:
        wanted = action_name.casefold()
        target = self.driver.execute_script(
            "var wanted = arguments[1];"
            "var nodes = document.querySelectorAll(arguments[0]);"
            "for (var i = 0; i < nodes.length; i++) {"
            "  var el = nodes[i];"
            "  if (!el.getClientRects().length) continue;"
            "  var st = window.getComputedStyle(el);"
            "  if (st.visibility === 'hidden' || st.display === 'none') continue;"
            "  var lbl = (el.getAttribute('title') || el.getAttribute('data-original-title') || '').trim();"
            "  if (!lbl) {"
            "    var ic = el.querySelector('i[title], i[data-original-title]');"
            "    if (ic) lbl = (ic.getAttribute('title') || ic.getAttribute('data-original-title') || '').trim();"
            "  }"
            "  var txt = (el.textContent || '').replace(/\\s+/g, ' ').trim();"
            "  if (lbl.toLowerCase().indexOf(wanted) !== -1 || txt.toLowerCase().indexOf(wanted) !== -1) return el;"
            "}"
            "return null;",
            self.ACTION_BUTTONS_SELECTOR,
            wanted,
        )
        if target is None:
            raise LookupError(f"Row action '{action_name}' was not found.")
        self.click(target)

    def unlock_user_if_locked(self, base_url: str, users_route: str, username: str) -> bool:
        """Search ``username`` on Users list and click Unlock if the user is currently locked."""
        self.open(base_url, users_route)
        self.search_table(username)
        try:
            self.select_row_by_text(username)
        except LookupError:
            return False
        actions = [a.casefold() for a in self.visible_row_action_labels()]
        if not any("unlock" in a for a in actions):
            return False
        self.click_row_action("Unlock")
        try:
            confirm_btn = self.fast_wait(3).until(
                lambda _d: (
                    self.visible_elements(
                        By.CSS_SELECTOR,
                        ".swal2-confirm, .sweet-alert button.confirm, #userActionConfirmBtn, .modal.in button.btn-primary, .modal.in button.btn-success",
                    )
                    or [None]
                )[0]
            )
            if confirm_btn is not None:
                self.click(confirm_btn)
        except TimeoutException:
            pass
        self.wait_for_ajax_idle(timeout=8)
        self.dismiss_growl_notifications()
        return True

    def open_add_user_request_form(self) -> None:
        btn = self.fast_wait(10).until(EC.visibility_of_element_located(self.ADD_USER_BTN))
        self.click(btn)
        self.wait_for_page_load()
        self.fast_wait(12).until(EC.visibility_of_element_located(self.FIRST_NAME_INPUT))
        self.wait_for_ajax_idle(timeout=8)

    def select_first_available_role(self) -> str:
        select_el = self.fast_wait(10).until(EC.presence_of_element_located(self.ROLE_SELECT))
        chosen = self.driver.execute_script(
            "var sel = arguments[0];"
            "for (var i = 0; i < sel.options.length; i++) {"
            "  var o = sel.options[i];"
            "  var v = (o.value || '').trim();"
            "  var t = (o.textContent || '').trim();"
            "  if (v && t.toLowerCase().indexOf('nothing selected') === -1) {"
            "    if (window.jQuery && window.jQuery.fn && window.jQuery.fn.selectpicker) {"
            "      window.jQuery(sel).selectpicker('val', v).trigger('change');"
            "    } else {"
            "      sel.value = v;"
            "      sel.dispatchEvent(new Event('change', {bubbles: true}));"
            "      if (window.jQuery) window.jQuery(sel).trigger('change');"
            "    }"
            "    return {val: v, label: t};"
            "  }"
            "}"
            "return null;",
            select_el,
        )
        if not chosen:
            raise LookupError("No selectable roles found in #role_select.")
        final_val = (select_el.get_attribute("value") or "").strip()
        if not final_val:
            raise AssertionError(f"Failed to select role '{chosen['label']}' in #role_select.")
        return str(chosen["label"])

    def select_status_if_requested(self, status_label: str) -> None:
        """Select a user status (e.g. 'Inactive', 'Blocked') in the Add/Edit User form when requested."""
        if not status_label:
            return
        selects = self.driver.find_elements(*self.STATUS_SELECT)
        if not selects:
            raise LookupError(f"Status dropdown not found on user form when setting '{status_label}'.")
        chosen = self.driver.execute_script(
            "var sel = arguments[0], wanted = arguments[1].toLowerCase();"
            "for (var i = 0; i < sel.options.length; i++) {"
            "  var o = sel.options[i];"
            "  var t = (o.textContent || '').trim().toLowerCase();"
            "  var v = (o.value || '').trim().toLowerCase();"
            "  if (t === wanted || t.indexOf(wanted) !== -1 || v === wanted) {"
            "    if (window.jQuery && window.jQuery.fn && window.jQuery.fn.selectpicker) {"
            "      window.jQuery(sel).selectpicker('val', o.value).trigger('change');"
            "    } else {"
            "      sel.value = o.value;"
            "      sel.dispatchEvent(new Event('change', {bubbles: true}));"
            "      if (window.jQuery) window.jQuery(sel).trigger('change');"
            "    }"
            "    return o.textContent.trim();"
            "  }"
            "}"
            "return null;",
            selects[0],
            status_label.strip(),
        )
        if not chosen:
            raise LookupError(f"Status option '{status_label}' not found in user status dropdown.")

    def fill_and_submit_user_request(
        self,
        *,
        first_name: str,
        last_name: str,
        username: str,
        email: str,
        password: str,
        comment: str = "",
        status: str = "",
    ) -> tuple[str, str]:
        self.set_value(self.fast_wait(10).until(EC.visibility_of_element_located(self.FIRST_NAME_INPUT)), first_name)
        self.set_value(self.fast_wait(10).until(EC.visibility_of_element_located(self.LAST_NAME_INPUT)), last_name)
        self.set_value(self.fast_wait(10).until(EC.visibility_of_element_located(self.USERNAME_INPUT)), username)
        self.set_value(self.fast_wait(10).until(EC.visibility_of_element_located(self.EMAIL_INPUT)), email)
        selected_role = self.select_first_available_role()
        if status:
            self.select_status_if_requested(status)
        self.set_value(self.fast_wait(10).until(EC.visibility_of_element_located(self.PASSWORD_INPUT)), password)
        self.set_value(self.fast_wait(10).until(EC.visibility_of_element_located(self.CONFIRM_PASSWORD_INPUT)), password)
        if comment:
            self.set_value(self.fast_wait(10).until(EC.visibility_of_element_located(self.COMMENT_INPUT)), comment)

        submit_btn = self.fast_wait(10).until(EC.element_to_be_clickable(self.ADD_USER_SUBMIT_BTN))
        self.click(submit_btn)
        confirm_msg = self._wait_for_submission_confirmation("add_user", "User approval request submission")
        return confirm_msg, selected_role

    def create_user_request(
        self,
        username: str,
        password: str,
        email: str,
        *,
        first_name: str = "QA",
        last_name: str = "",
        status: str = "",
    ) -> str:
        """Open the Add User Request form, submit a new user request, and return confirmation."""
        self.open_add_user_request_form()
        confirm_msg, _role = self.fill_and_submit_user_request(
            first_name=first_name,
            last_name=last_name or username,
            username=username,
            email=email,
            password=password,
            comment=f"Automated user request for {username}",
            status=status,
        )
        if not confirm_msg:
            raise AssertionError(f"Expected confirmation message after creating request for '{username}'.")
        return confirm_msg

    @classmethod
    def _is_error_toast_text(cls, msg: str) -> bool:
        low = (msg or "").strip().casefold()
        if not low:
            return False
        if "success" in low or "congratulations" in low:
            return False
        return any(kw in low for kw in cls.ERROR_TEXT_KEYWORDS)

    def _read_visible_toast(self) -> str:
        return (
            self.driver.execute_script(
                "var els = document.querySelectorAll(arguments[0]);"
                "for (var i = 0; i < els.length; i++) {"
                "  if (!els[i].getClientRects().length) continue;"
                "  var txt = (els[i].textContent || '').replace(/\\s+/g, ' ').trim();"
                "  if (txt) return txt;"
                "}"
                "return '';",
                self.SUCCESS_TOAST_SELECTOR,
            )
            or ""
        )

    def _read_visible_errors(self) -> list[str]:
        return [
            " ".join((el.text or "").split())
            for el in self.visible_elements(By.CSS_SELECTOR, self.ERROR_TOAST_SELECTOR)
            if (el.text or "").strip()
        ]

    def _wait_for_submission_confirmation(self, form_url_fragment: str, action_label: str) -> str:
        confirm_msg = [""]

        def _settled(_d) -> bool:
            txt = self._read_visible_toast()
            if txt:
                confirm_msg[0] = txt
            for ok_btn in self.visible_elements(By.CSS_SELECTOR, ".swal2-confirm, .sweet-alert button.confirm"):
                try:
                    self.click(ok_btn)
                except Exception:
                    pass
            return bool(confirm_msg[0]) and form_url_fragment not in self.driver.current_url.casefold()

        try:
            self.fast_wait(15).until(_settled)
        except TimeoutException:
            pass

        if confirm_msg[0] and self._is_error_toast_text(confirm_msg[0]):
            raise AssertionError(
                f"{action_label} returned an error alert instead of success confirmation: '{confirm_msg[0]}'."
            )

        if not confirm_msg[0] and form_url_fragment in self.driver.current_url.casefold():
            errors = self._read_visible_errors()
            raise AssertionError(
                f"{action_label} did not produce a confirmation message. "
                f"Errors: {errors or ['none']} (URL: {self.driver.current_url})."
            )

        self.wait_for_page_load()
        self.wait_for_ajax_idle(timeout=8)
        return confirm_msg[0]

    def _open_edit_form_from_selected_row(self) -> None:
        edit_btn = self.fast_wait(10).until(EC.element_to_be_clickable(self.EDIT_USER_BTN))
        self.click(edit_btn)
        self.wait_for_page_load()
        self.fast_wait(12).until(
            lambda d: "edit_user" in d.current_url.casefold()
            and self.visible_elements(*self.FIRST_NAME_INPUT)
        )
        self.wait_for_ajax_idle(timeout=8)

    def edit_selected_user_and_submit(self, updated_value: str = "") -> str:
        """Open Edit User Request for the already-selected row, update fields, and submit."""
        self._open_edit_form_from_selected_row()
        ts = time.strftime("%m%d%H%M%S")
        confirm_msg = self.update_and_submit_user_request(
            last_name=updated_value,
            position=updated_value or f"QA Updated {ts}",
            comment=f"Updated ({updated_value or ts})",
        )
        if not confirm_msg:
            raise AssertionError("Expected a confirmation message after submitting user update request.")
        return confirm_msg

    def update_and_submit_user_request(
        self,
        *,
        last_name: str = "",
        position: str = "",
        comment: str = "",
    ) -> str:
        if last_name:
            self.set_value(self.fast_wait(10).until(EC.visibility_of_element_located(self.LAST_NAME_INPUT)), last_name)
        if position:
            self.set_value(self.fast_wait(10).until(EC.visibility_of_element_located(self.POSITION_INPUT)), position)
        if comment:
            self.set_value(self.fast_wait(10).until(EC.visibility_of_element_located(self.COMMENT_INPUT)), comment)

        submit_btn = self.fast_wait(10).until(EC.element_to_be_clickable(self.EDIT_USER_SUBMIT_BTN))
        self.click(submit_btn)
        return self._wait_for_submission_confirmation("edit_user", "User update request submission")

    def assert_activity_logged(
        self,
        base_url: str,
        route: str,
        expected_keywords: list[str],
        *,
        target_username: str = "",
    ) -> str:
        """Open Core Activity Report and verify a visible row matches target_username + all expected keywords."""
        self.open(base_url, route)
        all_kws = ([target_username] if target_username else []) + list(expected_keywords)
        keywords = list(dict.fromkeys(k.strip().casefold() for k in all_kws if k and k.strip()))

        def _scan() -> str:
            for row_txt in self.read_visible_rows_text(limit=40):
                row_cf = row_txt.casefold()
                if all(kw in row_cf for kw in keywords):
                    return row_txt[:150]
            return ""

        matched = _scan()
        if matched:
            return matched

        search_term = target_username.strip() if target_username.strip() else (keywords[0] if keywords else "")
        if search_term:
            self.search_table(search_term)
            matched = _scan()
            if matched:
                return matched

        top_rows = self.read_visible_rows_text(limit=3)
        raise AssertionError(
            f"Expected activity row matching {keywords}, but none matched. "
            f"Top visible rows: {top_rows}"
        )

    def find_row_containing(self, needle: str, timeout: float = 8) -> str:
        wanted = needle.casefold()

        def _find(_d):
            for txt in self.read_visible_rows_text(limit=50):
                if wanted in txt.casefold():
                    return txt
            return False

        try:
            return str(self.fast_wait(timeout).until(_find))
        except TimeoutException:
            return ""

    def assert_user_presence(self, username: str, should_exist: bool = True) -> str:
        """Search the current table for ``username`` and assert whether a matching row exists."""
        self.search_table(username)
        matched = self.find_row_containing(username, timeout=5 if should_exist else 2)
        if matched and "no matching records" in matched.casefold():
            matched = ""
        if should_exist and not matched:
            raise AssertionError(
                f"Expected user '{username}' to be present in table, but none found (URL: {self.driver.current_url})."
            )
        if not should_exist and matched:
            raise AssertionError(
                f"Expected user '{username}' NOT to be present in table, but found: '{matched}'."
            )
        return matched

    def verify_approval_row_status(
        self,
        username: str,
        expected_status: str,
        *,
        require_update: bool = False,
    ) -> str:
        """Search User Approval Requests for ``username`` and assert a row shows ``expected_status``."""
        self.search_table(username)
        rows = self.read_visible_rows_text(limit=25)
        u_low = username.casefold()
        s_low = expected_status.casefold()
        for row in rows:
            r_low = row.casefold()
            if u_low in r_low and s_low in r_low and (not require_update or "update" in r_low):
                return row
        raise AssertionError(
            f"Expected {'Update ' if require_update else ''}request row for '{username}' with status "
            f"'{expected_status}' in User Approval Requests, found rows: {rows[:3]}"
        )

    def verify_login_report_state(
        self,
        base_url: str,
        login_report_route: str,
        username: str,
        value: str,
        *,
        should_contain: bool,
    ) -> str:
        """
        Positive-control check on Login Report: first confirms ``username`` has a visible login row,
        then verifies ``value`` is present or absent in that user's row.
        """
        self.open(base_url, login_report_route)
        row = self.find_row_containing(username, timeout=6)
        if not row:
            self.search_table(username)
            row = self.find_row_containing(username, timeout=6)
        if not row:
            raise AssertionError(
                f"Positive control failed: no Login Report row found for '{username}' "
                f"(URL: {self.driver.current_url})."
            )
        has_val = value.casefold() in row.casefold()
        if should_contain and not has_val:
            raise AssertionError(
                f"Expected updated value '{value}' in Login Report row for '{username}', got: '{row[:160]}'"
            )
        if not should_contain and has_val:
            raise AssertionError(
                f"Unexpected unapproved/rejected value '{value}' appeared in Login Report row for '{username}': '{row[:160]}'"
            )
        return row

    def verify_my_profile_state(
        self,
        base_url: str,
        value: str,
        *,
        should_contain: bool,
    ) -> str:
        """Open the logged-in user's My Profile / Update Profile screen and verify ``value`` presence/absence."""
        profile_text = ""
        # Try clicking My Profile in header dropdown first, then fallback to common V6 profile route
        opened = bool(
            self.driver.execute_script(
                "var links = document.querySelectorAll('a[href]');"
                "for (var i = 0; i < links.length; i++) {"
                "  var txt = (links[i].textContent || '').toLowerCase();"
                "  var href = (links[i].getAttribute('href') || '').toLowerCase();"
                "  if (txt.indexOf('my profile') !== -1 || href.indexOf('profile') !== -1) {"
                "    window.location.href = links[i].href;"
                "    return true;"
                "  }"
                "}"
                "return false;"
            )
        )
        if not opened:
            self.safe_get(f"{base_url.rstrip('/')}/admin/user/profile/")
        self.wait_for_page_load(timeout=12)
        self.wait_for_ajax_idle(timeout=8)

        profile_text = (
            self.driver.execute_script(
                "var parts = [document.body ? (document.body.innerText || '') : ''];"
                "document.querySelectorAll('input, textarea').forEach(function(el) {"
                "  if (el.type !== 'hidden' && el.type !== 'password' && el.value) parts.push(el.value);"
                "});"
                "return parts.join(' ');"
            )
            or ""
        )
        if not profile_text.strip():
            raise AssertionError(f"My Profile page rendered blank at {self.driver.current_url}.")
        has_val = value.casefold() in profile_text.casefold()
        if should_contain and not has_val:
            raise AssertionError(
                f"Expected updated value '{value}' on My Profile page ({self.driver.current_url}), but it was not found."
            )
        if not should_contain and has_val:
            raise AssertionError(
                f"Unexpected unapproved/rejected value '{value}' appeared on My Profile page ({self.driver.current_url})."
            )
        return self.driver.current_url

    @staticmethod
    def _contains_username_token(items: list[str], username: str) -> bool:
        """Exact token match for ``username`` across table cells / <option> labels (never matches 'robo2' inside 'Robo2mation')."""
        u_low = (username or "").strip().casefold()
        if not u_low:
            return False
        token_re = re.compile(rf"(?<![a-z0-9._-]){re.escape(u_low)}(?![a-z0-9._-])")
        for raw in items:
            txt = " ".join((raw or "").split()).strip().casefold()
            if not txt:
                continue
            parens = re.findall(r"\(([^()]+)\)", txt)
            if parens:
                if any(p.strip() == u_low for p in parens):
                    return True
                continue
            if txt == u_low or token_re.search(txt):
                return True
        return False

    def verify_user_visible_in_modules(
        self,
        base_url: str,
        users_route: str,
        username: str,
    ) -> list[str]:
        """Verify ``username`` appears in Users list AND core system assignment screens (Groups, Departments, Branches)."""
        verified_places: list[str] = []
        missing_places: list[str] = []

        self.open(base_url, users_route)
        self.assert_user_presence(username, should_exist=True)
        verified_places.append("Users")

        module_checks = (
            ("Groups", "/admin/user/group_list"),
            ("Departments", "/admin/user/department"),
            ("Branches", "/admin/user/branch"),
        )

        for mod_name, mod_route in module_checks:
            self.open(base_url, mod_route)
            # Inspect table cells & select options (NOT page header/footer branding like 'Robo2mation')
            items = self._collect_user_candidate_entries()
            if self._contains_username_token(items, username):
                verified_places.append(mod_name)
                continue

            found_in_modal = False
            try:
                rows = self.visible_rows(timeout=3)
                if rows:
                    self._click_table_row(rows[0])
                else:
                    tree_nodes = self.visible_elements(
                        By.CSS_SELECTOR, ".jstree-anchor, .tree-node, ul.tree li a"
                    )
                    if tree_nodes:
                        self.click(tree_nodes[0])
                assign_btns = self.visible_elements(
                    By.CSS_SELECTOR,
                    "a[title*='Assign User' i], button[title*='Assign User' i], "
                    "i[title*='Assign User' i], #assign_user_button, a[id*='assign_user' i]",
                )
                if assign_btns:
                    self.click(assign_btns[0])
                    self.wait_for_ajax_idle(timeout=6)
                    time.sleep(0.4)
                    items = self._collect_user_candidate_entries()
                    if self._contains_username_token(items, username):
                        found_in_modal = True
                if not found_in_modal:
                    # Branches & Departments use a jsTree right-click context menu ('Assign User' / 'Edit')
                    tree_nodes = self.visible_elements(
                        By.CSS_SELECTOR, "a.jstree-anchor, a[id$='_anchor']"
                    )
                    if tree_nodes:
                        ActionChains(self.driver).click(tree_nodes[0]).context_click(tree_nodes[0]).perform()
                        time.sleep(0.3)
                        ctx_items = self.visible_elements(By.CSS_SELECTOR, "ul.vakata-context a, body > ul > li > a")
                        assign_ctx = next(
                            (a for a in ctx_items if "assign" in (a.text or "").casefold()),
                            next((a for a in ctx_items if "edit" in (a.text or "").casefold()), None),
                        )
                        if assign_ctx is not None:
                            self.click(assign_ctx)
                            self.wait_for_ajax_idle(timeout=6)
                            time.sleep(0.4)
                            items = self._collect_user_candidate_entries()
                            if self._contains_username_token(items, username):
                                found_in_modal = True
                            else:
                                # User may already belong to another branch/dept (excluded from 'Assignable free Users');
                                # check the 'Edit' modal's Manager dropdown which lists all system users.
                                self.driver.execute_script(
                                    "if (window.jQuery && window.jQuery.fn && window.jQuery.fn.modal) {"
                                    "  window.jQuery('.modal.in, .modal.show').modal('hide');"
                                    "}"
                                )
                                time.sleep(0.3)
                                ActionChains(self.driver).click(tree_nodes[0]).context_click(tree_nodes[0]).perform()
                                time.sleep(0.3)
                                ctx2 = self.visible_elements(By.CSS_SELECTOR, "ul.vakata-context a, body > ul > li > a")
                                edit_ctx = next((a for a in ctx2 if "edit" in (a.text or "").casefold()), None)
                                if edit_ctx is not None:
                                    self.click(edit_ctx)
                                    self.wait_for_ajax_idle(timeout=6)
                                    time.sleep(0.4)
                                    items2 = self._collect_user_candidate_entries()
                                    if self._contains_username_token(items2, username):
                                        found_in_modal = True
            except Exception:
                pass
            if found_in_modal:
                verified_places.append(mod_name)
            else:
                missing_places.append(mod_name)

        if missing_places:
            raise AssertionError(
                f"Expected user '{username}' to be visible across all checked system modules "
                f"(Groups/Departments/Branches); verified in {verified_places}, missing in {missing_places}."
            )
        return verified_places

    def _collect_user_candidate_entries(self) -> list[str]:
        """Collect table cells, select options, and modal list items (excluding navbar/footer branding)."""
        return (
            self.driver.execute_script(
                "var out = [];"
                "document.querySelectorAll("
                "  'select option, table tbody td, .modal li, .modal label, .modal option, "
                "   .modal .list-group-item, .modal .ms-elem-selectable, .modal .ms-elem-selection, "
                "   .modal p, .modal span, .select2-results__option, .dropdown-menu li a'"
                ").forEach(function(el) {"
                "  var t = (el.textContent || '').replace(/\\s+/g, ' ').trim();"
                "  if (t && t.length < 180) out.push(t);"
                "});"
                "return out;"
            )
            or []
        )

    def _submit_checker_modal_action(
        self,
        trigger_locator,
        *,
        comment: str = "",
        clear_comment: bool = False,
        action_label: str = "Checker action",
        verify_mandatory: bool = False,
    ) -> str:
        """Open #userActionModal via trigger button (if not already open), fill/clear comment, confirm, and return message."""
        if not self.visible_elements(*self.USER_ACTION_MODAL):
            trigger = self.fast_wait(10).until(EC.element_to_be_clickable(trigger_locator))
            self.click(trigger)
        self.fast_wait(10).until(EC.visibility_of_element_located(self.USER_ACTION_MODAL))
        confirm_btn = self.fast_wait(10).until(EC.element_to_be_clickable(self.USER_ACTION_CONFIRM_BTN))

        if verify_mandatory:
            comment_box = self.fast_wait(10).until(EC.visibility_of_element_located(self.USER_ACTION_COMMENT))
            comment_box.clear()
            self.click(confirm_btn)
            time.sleep(0.4)
            if not self.visible_elements(*self.USER_ACTION_MODAL):
                raise AssertionError(
                    "Expected blank reject comment to be blocked by mandatory validation, but modal closed."
                )

        if clear_comment and not comment:
            comment_boxes = self.visible_elements(*self.USER_ACTION_COMMENT)
            if comment_boxes:
                comment_boxes[0].clear()
        elif comment:
            comment_box = self.fast_wait(10).until(EC.visibility_of_element_located(self.USER_ACTION_COMMENT))
            self.set_value(comment_box, comment)
        self.click(confirm_btn)

        confirm_msg = [""]

        def _done(_d) -> bool:
            txt = self._read_visible_toast()
            if txt:
                confirm_msg[0] = txt
            for ok_btn in self.visible_elements(By.CSS_SELECTOR, ".swal2-confirm, .sweet-alert button.confirm"):
                try:
                    self.click(ok_btn)
                except Exception:
                    pass
            return bool(confirm_msg[0]) and not self.visible_elements(*self.USER_ACTION_MODAL)

        try:
            self.fast_wait(15).until(_done)
        except TimeoutException:
            pass

        self.wait_for_ajax_idle(timeout=8)
        if confirm_msg[0] and self._is_error_toast_text(confirm_msg[0]):
            raise AssertionError(
                f"{action_label} returned an error alert instead of success confirmation: '{confirm_msg[0]}'."
            )
        if not confirm_msg[0]:
            errors = self._read_visible_errors()
            raise AssertionError(
                f"{action_label} did not produce a confirmation message. "
                f"Errors: {errors or ['none']} (URL: {self.driver.current_url})."
            )
        return confirm_msg[0]

    def approve_selected_request(self, comment: str = "") -> str:
        """Approve the currently selected user approval request via #userActionModal."""
        return self._submit_checker_modal_action(
            self.APPROVE_REQUEST_BTN,
            comment=comment,
            action_label="Approve user request",
        )

    def reject_selected_request(self, comment: str = "", verify_mandatory: bool = False) -> str:
        """Reject the currently selected user approval request via #userActionModal (empty comment supported)."""
        return self._submit_checker_modal_action(
            self.REJECT_REQUEST_BTN,
            comment=comment,
            clear_comment=(comment == ""),
            action_label="Reject user request",
            verify_mandatory=verify_mandatory,
        )
