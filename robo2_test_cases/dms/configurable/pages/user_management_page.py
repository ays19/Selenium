"""Page Object for User Management: Users & User Approval Requests panels (fast atomic-JS POM)."""
from __future__ import annotations

from pathlib import Path
import time

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from report.pages.base_page import POLL_INTERVAL, BasePage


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
    TOAST_OR_ALERT_SELECTOR = (
        ".toast-message, .alert-success, .alert-info, .alert[data-notify='container'], "
        "[data-growl='container'], .growl-animated, .sweet-alert, .swal2-popup, .notify-msg"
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
                raise AssertionError(
                    f"User Approval Requests feature is disabled on the server "
                    f"(route '{route}' rendered 'Please select your desired menu'). "
                    f"Enable User Maker-Checker / User Approval in ECM V6 server settings."
                )

    def assert_panels_visible(self) -> None:
        users_links = self.visible_elements(*self.USERS_PANEL_LINK)
        approval_links = self.visible_elements(*self.APPROVAL_PANEL_LINK)
        if not users_links or not approval_links:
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
        """Wait until page scripts finish and DataTable is initialized (prevents eager-load Enter-key race)."""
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

    def search_table(self, query: str) -> None:
        self.dismiss_growl_notifications()
        self.deselect_rows()
        self._wait_for_datatable_ready(timeout=10)
        search_box = self.fast_wait(10).until(EC.visibility_of_element_located(self.TABLE_SEARCH_INPUT))
        before_info = self._datatable_info_text()
        self.set_value(search_box, query)
        search_box.send_keys(Keys.ENTER)
        self.wait_for_ajax_idle(timeout=8)

        wanted = (query or "").strip().casefold()
        if not wanted:
            return

        def _filtered_or_changed(_d) -> bool:
            info = self._datatable_info_text()
            if info and before_info and info != before_info:
                return True
            for row in self.read_visible_rows_text(limit=20):
                if wanted in row.casefold():
                    return True
            return False

        try:
            self.fast_wait(2.5).until(_filtered_or_changed)
        except TimeoutException:
            # Retry Enter + synthetic keyup in case DataTable listener bound slightly after first Enter
            search_box = self.fast_wait(5).until(EC.visibility_of_element_located(self.TABLE_SEARCH_INPUT))
            if (search_box.get_attribute("value") or "").strip().casefold() != wanted:
                self.set_value(search_box, query)
            self._trigger_search_enter(search_box)
            self.wait_for_ajax_idle(timeout=8)

    def sort_first_sortable_column(self) -> str:
        target = self.driver.execute_script(
            "var ths = document.querySelectorAll(arguments[0]);"
            "for (var i = 0; i < ths.length; i++) {"
            "  var h = ths[i];"
            "  if (!h.getClientRects().length) continue;"
            "  var cls = h.className || '';"
            "  var txt = (h.textContent || '').trim();"
            "  if (txt && cls.indexOf('sorting') !== -1 && cls.indexOf('sorting_disabled') === -1) return h;"
            "}"
            "return null;",
            self.TABLE_HEADERS_SELECTOR,
        )
        if target is None:
            raise LookupError("No sortable column headers found in the table.")
        label = (target.text or "").strip()
        self.click(target)
        self.wait_for_ajax_idle(timeout=8)
        return label

    def test_column_toggle(self) -> None:
        toggle = self.fast_wait(10).until(EC.element_to_be_clickable(self.COLUMN_TOGGLE_BTN))
        self.click(toggle)
        items = self.fast_wait(5).until(
            lambda _d: self.visible_elements(*self.COLUMN_TOGGLE_ITEMS) or False
        )
        if not items:
            raise LookupError("Column toggle menu opened, but no column visibility items were found.")
        self.click(items[-1])
        self.click(items[-1])
        self.click(toggle)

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

    def _has_queued_notice(self) -> bool:
        txt = (
            self.driver.execute_script(
                "var parts = [];"
                "document.querySelectorAll(arguments[0]).forEach(function(el) {"
                "  if (el.getClientRects().length) parts.push(el.textContent || '');"
                "});"
                "return parts.join(' ').toLowerCase();",
                self.TOAST_OR_ALERT_SELECTOR,
            )
            or ""
        )
        return any(w in txt for w in self.QUEUED_NOTICE_WORDS)

    def download_export(self, action: str, download_folder: Path, timeout: int = 20) -> str:
        """Click Copy/CSV/Excel export, verify file (or queued notice for >100 rows), and clean temp files."""
        download_folder.mkdir(parents=True, exist_ok=True)
        before = {p.name for p in download_folder.glob("*") if p.is_file()}

        self.dismiss_growl_notifications()
        trigger = self.fast_wait(10).until(EC.element_to_be_clickable(self.DOWNLOAD_BTN))
        self.click(trigger)

        key = action.casefold()
        btn = self.fast_wait(5).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, f".data-table-btn-list .buttons-{key}"))
        )
        self.click(btn)

        if key == "copy":
            return "Copy"

        def _done(_d):
            if not list(download_folder.glob("*.crdownload")) and not list(download_folder.glob("*.tmp")):
                new_files = [
                    p for p in download_folder.glob("*")
                    if p.is_file() and p.name not in before
                ]
                if new_files:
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
        name = file_path.name
        if file_path.stat().st_size == 0:
            raise AssertionError(f"Downloaded export file '{name}' was empty (0 bytes).")
        try:
            file_path.unlink(missing_ok=True)
        except OSError:
            pass
        return name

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
        checkboxes = target_row.find_elements(By.CSS_SELECTOR, "input[type='checkbox']")
        if checkboxes:
            target_el = checkboxes[0]
        else:
            cells = target_row.find_elements(By.TAG_NAME, "td")
            target_el = cells[0] if cells else target_row

        # Do not ignore StaleElementReferenceException here so caller retry loops can re-fetch rows immediately
        WebDriverWait(self.driver, 5, poll_frequency=POLL_INTERVAL).until(
            lambda _d: target_el.is_displayed() and target_el.is_enabled()
        )
        self.driver.execute_script("arguments[0].scrollIntoView({block:'center', inline:'nearest'});", target_el)

        for _attempt in range(2):
            try:
                target_el.click()
            except (ElementClickInterceptedException, ElementNotInteractableException):
                self.dismiss_transient_banners()
                try:
                    target_el.click()
                except (ElementClickInterceptedException, ElementNotInteractableException):
                    self.driver.execute_script("arguments[0].click();", target_el)

            try:
                self.fast_wait(2).until(lambda _d: self._is_row_selected())
                return
            except TimeoutException:
                continue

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

    def assert_row_actions_present(self, expected_actions: list[str]) -> list[str]:
        available = self.visible_row_action_labels()
        norm_avail = [a.casefold() for a in available]
        missing = [
            req for req in expected_actions
            if not any(req.casefold() in a for a in norm_avail)
        ]
        if missing:
            raise AssertionError(
                f"Missing expected row actions: {missing}. Visible actions: {available}"
            )
        return available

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
        # Confirm any SweetAlert / Bootstrap modal confirmation if shown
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

    def fill_and_submit_user_request(
        self,
        *,
        first_name: str,
        last_name: str,
        username: str,
        email: str,
        password: str,
        comment: str = "",
    ) -> tuple[str, str]:
        self.set_value(self.fast_wait(10).until(EC.visibility_of_element_located(self.FIRST_NAME_INPUT)), first_name)
        self.set_value(self.fast_wait(10).until(EC.visibility_of_element_located(self.LAST_NAME_INPUT)), last_name)
        self.set_value(self.fast_wait(10).until(EC.visibility_of_element_located(self.USERNAME_INPUT)), username)
        self.set_value(self.fast_wait(10).until(EC.visibility_of_element_located(self.EMAIL_INPUT)), email)
        selected_role = self.select_first_available_role()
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
        )
        if not confirm_msg:
            raise AssertionError(f"Expected confirmation message after creating request for '{username}'.")
        return confirm_msg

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
                self.TOAST_OR_ALERT_SELECTOR,
            )
            or ""
        )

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

        if not confirm_msg[0] and form_url_fragment in self.driver.current_url.casefold():
            errors = [
                el.text.strip()
                for el in self.visible_elements(
                    By.CSS_SELECTOR,
                    ".alert-danger, .toast-error, .text-danger, .help-block, .errorlist, .invalid-feedback",
                )
                if (el.text or "").strip()
            ]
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

    def assert_activity_logged(self, base_url: str, route: str, expected_keywords: list[str]) -> str:
        """Open the activity report and verify a visible row matches all expected keywords."""
        self.open(base_url, route)
        keywords = [k.strip().casefold() for k in expected_keywords if k and k.strip()]

        def _scan() -> str:
            for row_txt in self.read_visible_rows_text(limit=40):
                row_cf = row_txt.casefold()
                if all(kw in row_cf for kw in keywords):
                    return row_txt[:140]
            return ""

        matched = _scan()
        if matched:
            return matched

        # Fallback: search by the most specific keyword (e.g. target username)
        if keywords:
            self.search_table(keywords[0])
            matched = _scan()
            if matched:
                return matched

        top_rows = self.read_visible_rows_text(limit=3)
        raise AssertionError(
            f"Expected activity row matching {expected_keywords}, but none matched. "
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

    def assert_user_presence(self, username: str, should_exist: bool = True) -> None:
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

    def _submit_checker_modal_action(
        self,
        trigger_locator,
        *,
        comment: str = "",
        action_label: str = "Checker action",
        verify_mandatory: bool = False,
    ) -> str:
        """Open #userActionModal via trigger button (if not already open), fill comment, confirm, and return message."""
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

        if comment:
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
        if not confirm_msg[0]:
            errors = [
                " ".join((el.text or "").split())
                for el in self.visible_elements(
                    By.CSS_SELECTOR,
                    ".alert-danger, .toast-error, .text-danger, .help-block",
                )
                if (el.text or "").strip()
            ]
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

    def reject_selected_request(self, comment: str, verify_mandatory: bool = False) -> str:
        """Reject the currently selected user approval request via #userActionModal."""
        return self._submit_checker_modal_action(
            self.REJECT_REQUEST_BTN,
            comment=comment,
            action_label="Reject user request",
            verify_mandatory=verify_mandatory,
        )
