"""Page Object for Workflow case queue screens (Inbox, Draft, Query, At Risk, Overdue, Unclaimed, Participated)."""
from __future__ import annotations

import re
from typing import Sequence

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait

from .base_page import BasePage, SetupError


class CaseListPage(BasePage):
    """Encapsulates DataTable search, filtering, selection, priority, reminder, claim/unclaim, and bulk actions."""

    TABLE_SELECTORS = (
        ".dataTables_scrollBody table",
        "table.dataTable",
        ".dataTables_wrapper table",
        "table.table",
        "main table",
        "table",
    )
    SCROLL_HEAD_HEADER_LOCATOR = (By.CSS_SELECTOR, ".dataTables_scrollHead thead th")
    TABLE_HEADER_LOCATOR = (By.CSS_SELECTOR, "thead th")
    TABLE_ROW_LOCATOR = (By.CSS_SELECTOR, "tbody tr")
    EMPTY_ROW_CELL_SELECTOR = "td.dataTables_empty"

    SEARCH_INPUT_SELECTORS = (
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

    ROW_CHECKBOX_SELECTOR = "input[type='checkbox']"
    SELECT_ALL_CHECKBOX_SELECTOR = "thead input[type='checkbox'], input#select_all, input[name='select_all']"
    # Marked rows show a red flag next to the App ID: <span title="Priority Application"><i class="fa-solid fa-flag">
    PRIORITY_MARK_SELECTOR = "span[title='Priority Application'], i.fa-solid.fa-flag"
    THREE_DOT_SELECTOR = ".dropdown-toggle, [data-toggle='dropdown'], .three-dot, i[class*='more' i]"
    PREVIEW_MODAL_LOCATOR = (
        By.CSS_SELECTOR,
        ".modal.show, .modal.in, #preview_modal, #eform_preview_modal",
    )
    REMINDER_MODAL_LOCATOR = (
        By.CSS_SELECTOR,
        ".modal.show, .modal.in, #reminder_modal, #set_reminder_modal",
    )
    OPEN_APPLICATION_BTN_LOCATOR = (By.ID, "open_button")
    SUMMARY_BTN_LOCATOR = (By.ID, "summary_button")
    PRIORITY_BTN_LOCATOR = (By.ID, "set_priority_button")
    REMINDER_BTN_LOCATOR = (By.ID, "set_reminder_button")
    ACTION_POPUP_LOCATOR = (By.CSS_SELECTOR, ".datatable-popup")
    ACTION_POPUP_OPEN_LOCATOR = (By.CSS_SELECTOR, ".datatable-popup.toggled")
    UNCLAIM_BTN_LOCATOR = (By.ID, "unclaimed_button")
    PREVIEW_BTN_LOCATOR = (By.ID, "preview_eform_button")
    BULK_SUBMIT_BTN_LOCATOR = (By.ID, "bulk_submit_button")
    BULK_CONFIRM_BTN_LOCATOR = (By.ID, "submit_applications")
    BULK_MODAL_LOCATOR = (By.ID, "bulk_submission_modal")
    BULK_SUMMARY_LOCATOR = (By.ID, "total_failed_success_count")
    # Marked rows show a blue alarm clock: <span title="Reminder Notification"><i class="fa-solid fa-alarm-clock">
    REMINDER_MARK_SELECTOR = "span[title='Reminder Notification'], i.fa-solid.fa-alarm-clock"
    DOT_MODAL_LOCATOR = (By.ID, "dot-modal")
    REMINDER_INPUT_LOCATOR = (By.ID, "reminder-expiry-date")
    REMINDER_SAVE_LOCATOR = (By.ID, "set-reminder-time")

    # ------------------------------------------------------------------
    # Navigation & Table Inspection
    # ------------------------------------------------------------------

    def open_queue(self, base_url: str, route: str) -> None:
        base = base_url.rstrip("/")
        path = route if route.startswith("/") else f"/{route}"
        self.open_url(f"{base}{path}")
        self.assert_accessible()
        self.wait_for_table_ready()

    def _find_table(self) -> WebElement | None:
        for css in self.TABLE_SELECTORS:
            visible = self.visible_elements(By.CSS_SELECTOR, css)
            for tbl in visible:
                in_scroll_head = self.driver.execute_script(
                    "return Boolean(arguments[0].closest('.dataTables_scrollHead'));",
                    tbl,
                )
                if not in_scroll_head:
                    return tbl
        return None

    def wait_for_table_ready(self, timeout: int = 15) -> WebElement:
        self.wait_for_ajax_idle(timeout=timeout)
        try:
            table = WebDriverWait(self.driver, timeout).until(lambda _d: self._find_table())
            return table
        except TimeoutException as exc:
            raise SetupError("Case list table did not become visible on the page.") from exc

    def get_headers(self) -> list[str]:
        table = self.wait_for_table_ready()
        scroll_headers = [
            th.text.strip()
            for th in self.visible_elements(*self.SCROLL_HEAD_HEADER_LOCATOR)
            if th.text.strip()
        ]
        if scroll_headers:
            return scroll_headers
        return [
            th.text.strip()
            for th in table.find_elements(*self.TABLE_HEADER_LOCATOR)
            if th.is_displayed()
        ]

    def _non_empty_rows(self) -> list[WebElement]:
        table = self._find_table()
        if table is None:
            return []
        rows: list[WebElement] = []
        for tr in table.find_elements(*self.TABLE_ROW_LOCATOR):
            try:
                if not tr.is_displayed():
                    continue
                if tr.find_elements(By.CSS_SELECTOR, self.EMPTY_ROW_CELL_SELECTOR):
                    continue
                txt = tr.text.strip()
                if txt and "no matching records" not in txt.casefold() and "no data available" not in txt.casefold():
                    rows.append(tr)
            except StaleElementReferenceException:
                continue
        return rows

    def row_count(self) -> int:
        self.wait_for_ajax_idle()
        return len(self._non_empty_rows())

    def _column_headers(self, table: WebElement) -> list[str]:
        scroll_ths = self.driver.find_elements(*self.SCROLL_HEAD_HEADER_LOCATOR)
        if scroll_ths:
            return [th.text.strip() or f"col_{idx}" for idx, th in enumerate(scroll_ths)]
        return [
            th.text.strip() or f"col_{idx}"
            for idx, th in enumerate(table.find_elements(*self.TABLE_HEADER_LOCATOR))
        ]

    def get_visible_rows(self) -> list[dict[str, str]]:
        table = self.wait_for_table_ready()
        headers = self._column_headers(table)
        result: list[dict[str, str]] = []
        for tr in self._non_empty_rows():
            cells = tr.find_elements(By.TAG_NAME, "td")
            row_dict = {}
            for idx, cell in enumerate(cells):
                key = headers[idx] if idx < len(headers) else f"col_{idx}"
                row_dict[key] = cell.text.strip()
            result.append(row_dict)
        return result

    def assert_has_rows(self, context: str = "") -> int:
        count = self.row_count()
        if count <= 0:
            label = f" ({context})" if context else ""
            raise AssertionError(f"Expected at least one case row{label}, but the table is empty.")
        return count

    def find_row(self, identifier: str) -> WebElement | None:
        target = str(identifier).strip().casefold()
        for tr in self._non_empty_rows():
            try:
                if target in tr.text.casefold():
                    return tr
            except StaleElementReferenceException:
                continue
        return None

    def find_first_row(self) -> WebElement:
        rows = self._non_empty_rows()
        if not rows:
            raise SetupError("No application rows are currently visible in the table.")
        return rows[0]

    def assert_app_visible(self, app_id: str, timeout: int = 10) -> None:
        try:
            WebDriverWait(self.driver, timeout).until(lambda _d: self.find_row(app_id) is not None)
        except TimeoutException as exc:
            raise AssertionError(f"Expected application '{app_id}' in list, but it was not found.") from exc

    def assert_app_not_visible(self, app_id: str, timeout: int = 10) -> None:
        try:
            WebDriverWait(self.driver, timeout).until(lambda _d: self.find_row(app_id) is None)
        except TimeoutException as exc:
            raise AssertionError(f"Application '{app_id}' is still visible in list, expected it removed.") from exc

    def discover_row_values(self, columns: Sequence[str]) -> dict[str, str]:
        """Read sample field values from visible rows for data-driven search tests.

        Prefers the first visible row for each column; if a column cell is blank on
        row 1 (e.g. 'Sent By' for self-initiated Task 1 rows on My Participated),
        scans subsequent visible rows for the first non-empty value.
        """
        rows = self.get_visible_rows()
        if not rows:
            return {}
        discovered: dict[str, str] = {}
        for col in columns:
            wanted = self.normalize(col)
            if not wanted:
                continue
            for row in rows:
                for hdr, val in row.items():
                    if (wanted == self.normalize(hdr) or wanted in self.normalize(hdr)) and val:
                        discovered[col] = val
                        break
                if col in discovered:
                    break
        return discovered

    # ------------------------------------------------------------------
    # Search & Filters
    # ------------------------------------------------------------------

    def _search_box(self) -> WebElement:
        for css in self.SEARCH_INPUT_SELECTORS:
            found = self.visible_elements(By.CSS_SELECTOR, css)
            if found:
                return found[0]
        raise LookupError("Search input box was not found on the case list page.")

    def search(self, term: str) -> None:
        box = self._search_box()
        self.safe_send_keys(box, term, clear=True)
        box.send_keys(Keys.ENTER)
        self.wait_for_ajax_idle()

    def clear_search(self) -> None:
        box = self._search_box()
        self.safe_send_keys(box, "", clear=True)
        box.send_keys(Keys.ENTER)
        self.wait_for_ajax_idle()

    def assert_search_results_contain(self, term: str) -> int:
        rows = self._non_empty_rows()
        if not rows:
            raise AssertionError(f"Search for '{term}' returned zero rows.")
        needle = term.strip().casefold()
        for idx, tr in enumerate(rows, start=1):
            if needle not in tr.text.casefold():
                raise AssertionError(f"Row {idx} did not match search term '{term}': {tr.text}")
        return len(rows)

    @staticmethod
    def normalize_search_term(column_name: str, raw_value: str) -> str:
        """Extract searchable token (e.g., parenthesized username for 'Sent By' / 'Initiator' columns)."""
        cleaned = (raw_value or "").strip()
        col_norm = BasePage.normalize(column_name)
        if col_norm in ("sent by", "send by", "initiator"):
            match = re.search(r"\(([^()]+)\)\s*$", cleaned)
            if match:
                return match.group(1).strip()
        return cleaned

    def assert_search_results_match_column(self, column_name: str, term: str) -> int:
        """Verify a search on `column_name`.

        The Robo2mation search box is a GLOBAL (all-column) search, so:
        - every returned row must contain the term in SOME column, and
        - at least one row must contain it in the target column.
        Low-information terms (e.g. Task '1' / '2', which are just step numbers) also hit
        App IDs and dates, so rows whose Task cell differs are valid results and must not fail.
        """
        rows = self.get_visible_rows()
        if not rows:
            raise AssertionError(f"Search by '{column_name}' = '{term}' returned zero rows.")
        wanted_col = self.normalize(column_name)
        needle = term.strip().casefold()
        matched_key = next(
            (
                hdr for hdr in rows[0].keys()
                if wanted_col and (wanted_col == self.normalize(hdr) or wanted_col in self.normalize(hdr))
            ),
            None,
        )

        target_hits = 0
        for idx, row in enumerate(rows, start=1):
            if needle not in " ".join(row.values()).casefold():
                raise AssertionError(
                    f"Row {idx} does not contain search term '{term}' in any column: {row}"
                )
            if matched_key is not None and needle in row[matched_key].casefold():
                target_hits += 1
        if matched_key is not None and target_hits == 0:
            raise AssertionError(
                f"Search by '{column_name}' = '{term}' returned {len(rows)} row(s), "
                f"but none had '{term}' in column '{matched_key}'."
            )
        return len(rows)

    def assert_all_rows_match_column(self, column_name: str, expected: str) -> int:
        """Assert at least one row is shown and every visible row has `expected` in `column_name` (filter check)."""
        rows = self.get_visible_rows()
        if not rows:
            raise AssertionError(f"Filter by '{column_name}' = '{expected}' returned zero rows.")
        wanted_col = self.normalize(column_name)
        key = next(
            (
                hdr for hdr in rows[0].keys()
                if wanted_col and (wanted_col == self.normalize(hdr) or wanted_col in self.normalize(hdr))
            ),
            None,
        )
        if key is None:
            raise AssertionError(f"Column '{column_name}' was not found. Headers: {list(rows[0].keys())}")
        wanted = expected.strip().casefold()
        for idx, row in enumerate(rows, start=1):
            if wanted not in row[key].casefold():
                raise AssertionError(
                    f"Row {idx} column '{key}' ('{row[key]}') does not match filter '{expected}'."
                )
        return len(rows)

    def open_filter_panel(self) -> None:
        panels = self.visible_elements(*self.FILTER_PANEL_LOCATOR)
        if panels:
            return
        toggles = self.visible_elements(*self.FILTER_TOGGLE_LOCATOR)
        if toggles:
            self.click(toggles[0])
            self.wait_for_ajax_idle(timeout=5)

    def _apply_filter_value(self, label_candidates: Sequence[str], value: str) -> str:
        self.open_filter_panel()
        panel = self.visible_elements(*self.FILTER_PANEL_LOCATOR)
        root = panel[0] if panel else None

        for label in label_candidates:
            field = self.find_field(label, root=root)
            if field is not None:
                if field.tag_name.lower() == "select" and field.is_displayed():
                    select = Select(field)
                    for opt in select.options:
                        if value.casefold() in opt.text.casefold():
                            select.select_by_visible_text(opt.text)
                            self.wait_for_ajax_idle()
                            return opt.text.strip()
                else:
                    chosen = self.select_option(label, value, root=root)
                    self.wait_for_ajax_idle()
                    return chosen

        # Fallback: inspect visible bootstrap-select / select2 / select controls near the top toolbar
        for select_el in self.driver.find_elements(By.CSS_SELECTOR, "select"):
            try:
                opts = [o for o in select_el.find_elements(By.TAG_NAME, "option") if o.text.strip()]
                matched = [o for o in opts if value.casefold() in o.text.casefold()]
                if matched:
                    if select_el.is_displayed():
                        Select(select_el).select_by_visible_text(matched[0].text)
                        self.wait_for_ajax_idle()
                        return matched[0].text.strip()
                    sel_id = select_el.get_attribute("id")
                    if sel_id:
                        data_btns = self.visible_elements(By.CSS_SELECTOR, f"button[data-id='{sel_id}']")
                        if data_btns:
                            return self.pick_bootstrap_select(sel_id, value)
            except StaleElementReferenceException:
                continue

        raise SetupError(f"Could not locate filter control for {list(label_candidates)} with value '{value}'.")

    def filter_by_process(self, process_name: str) -> str:
        chosen = self._apply_filter_value(("Process", "Process Name"), process_name)
        self.wait_for_ajax_idle()
        return chosen

    def _set_filter_switch(self, input_id: str, enabled: bool, name: str) -> None:
        """Turn an on/off filter switch (hidden checkbox + visible label) on or off."""
        self.open_filter_panel()
        checkbox = self.driver.find_element(By.ID, input_id)
        if checkbox.is_selected() != enabled:
            switches = self.visible_elements(By.CSS_SELECTOR, f"label.ts-helper[for='{input_id}']")
            if not switches:
                raise SetupError(f"'{name}' filter switch was not found in the filter panel.")
            self.click(switches[0])
            self.wait_for_ajax_idle()
        if checkbox.is_selected() != enabled:
            raise AssertionError(f"'{name}' filter could not be turned {'on' if enabled else 'off'}.")

    def filter_by_priority(self, enabled: bool = True) -> None:
        self._set_filter_switch("filter-flag", enabled, "Priority")

    def filter_by_reminder(self, enabled: bool = True) -> None:
        self._set_filter_switch("filter_reminder", enabled, "Reminder")

    def filter_by_status(self, status: str) -> str:
        chosen = self._apply_filter_value(("Status",), status)
        self.wait_for_ajax_idle()
        return chosen

    def filter_by_initiator(self, initiator: str) -> str:
        chosen = self._apply_filter_value(("Initiator", "Sent By", "Send By"), initiator)
        self.wait_for_ajax_idle()
        return chosen

    # ------------------------------------------------------------------
    # Row Selection & Opening
    # ------------------------------------------------------------------

    def _resolve_row(self, identifier: str | None) -> WebElement:
        if identifier:
            row = self.find_row(identifier)
            if row is None:
                raise SetupError(f"Application row '{identifier}' was not found in the table.")
            return row
        return self.find_first_row()

    def _is_row_selected(self, row: WebElement) -> bool:
        try:
            if "selected" in (row.get_attribute("class") or "").split():
                return True
            boxes = row.find_elements(By.CSS_SELECTOR, self.ROW_CHECKBOX_SELECTOR)
            return bool(boxes and boxes[0].is_selected())
        except StaleElementReferenceException:
            return False

    def _is_action_toolbar_open(self) -> bool:
        popups = self.driver.find_elements(*self.ACTION_POPUP_LOCATOR)
        if not popups:
            return True
        return bool(self.driver.find_elements(*self.ACTION_POPUP_OPEN_LOCATOR))

    @staticmethod
    def _row_click_target(row: WebElement) -> WebElement:
        cells = [
            td for td in row.find_elements(By.TAG_NAME, "td")
            if td.is_displayed()
            and not td.find_elements(By.CSS_SELECTOR, "input[type='checkbox'], a")
        ]
        return cells[0] if cells else row

    def _selection_target(self, row: WebElement) -> WebElement:
        boxes = row.find_elements(By.CSS_SELECTOR, self.ROW_CHECKBOX_SELECTOR)
        return boxes[0] if boxes else self._row_click_target(row)

    def select_row(self, identifier: str | None = None, timeout: int = 5) -> WebElement:
        """Select the target row (or first row) and wait for row selection and toolbar state."""
        self.wait_for_ajax_idle()
        row = self._resolve_row(identifier)
        if self._is_row_selected(row) and self._is_action_toolbar_open():
            return row

        def _selection_ready(_d) -> WebElement | bool:
            current = self._resolve_row(identifier) if identifier is not None else self._resolve_row(None)
            return current if (self._is_row_selected(current) and self._is_action_toolbar_open()) else False

        def _make_wait(seconds: float) -> WebDriverWait:
            return WebDriverWait(
                self.driver,
                seconds,
                poll_frequency=0.1,
                ignored_exceptions=(StaleElementReferenceException, SetupError),
            )

        self.click(self._selection_target(row))
        try:
            return _make_wait(min(timeout, 1.5)).until(_selection_ready)
        except TimeoutException:
            row = self._resolve_row(identifier)

        # Fallback when native WebElement.click() is silently swallowed by Chrome/DataTables scroll container
        if not self._is_row_selected(row):
            target = self._selection_target(row)
            self.driver.execute_script("arguments[0].click();", target)
            try:
                return _make_wait(timeout).until(_selection_ready)
            except TimeoutException as exc:
                row = self._resolve_row(identifier)
                row_class = row.get_attribute("class") or ""
                raise AssertionError(
                    f"Failed to select row '{identifier or 'first'}' and open the action toolbar "
                    f"(row_class={row_class!r}, row_selected={self._is_row_selected(row)}, "
                    f"toolbar_open={self._is_action_toolbar_open()})."
                ) from exc

        row_class = row.get_attribute("class") or ""
        raise AssertionError(
            f"Row '{identifier or 'first'}' was selected, but the action toolbar did not open "
            f"(row_class={row_class!r}, row_selected={self._is_row_selected(row)}, "
            f"toolbar_open={self._is_action_toolbar_open()})."
        )

    def select_rows(self, identifiers: Sequence[str]) -> list[WebElement]:
        return [self.select_row(ident) for ident in identifiers]

    def select_all_rows(self) -> None:
        boxes = self.visible_elements(By.CSS_SELECTOR, self.SELECT_ALL_CHECKBOX_SELECTOR)
        if boxes:
            if not boxes[0].is_selected():
                self.click(boxes[0])
            return
        for row in self._non_empty_rows():
            row_boxes = row.find_elements(By.CSS_SELECTOR, self.ROW_CHECKBOX_SELECTOR)
            if row_boxes and not row_boxes[0].is_selected():
                self.click(row_boxes[0])

    def double_click_row(self, identifier: str | None = None) -> None:
        row = self._resolve_row(identifier)
        cells = [
            td for td in row.find_elements(By.TAG_NAME, "td")
            if td.is_displayed()
            and not td.find_elements(By.CSS_SELECTOR, "input[type='checkbox'], a")
        ]
        target = cells[1] if len(cells) > 1 else (cells[0] if cells else row)
        self.double_click(target)
        self.wait_for_page_load()
        self.wait_for_ajax_idle()

    def open_application(self, identifier: str | None = None, via: str = "double_click") -> None:
        if via == "button":
            self.select_row(identifier)
            try:
                open_btn = WebDriverWait(self.driver, 6, poll_frequency=0.2).until(
                    EC.element_to_be_clickable(self.OPEN_APPLICATION_BTN_LOCATOR)
                )
                self.click(open_btn)
            except TimeoutException:
                self.click_label("Open Application")
            self.wait_for_page_load()
            self.wait_for_ajax_idle()
        else:
            self.double_click_row(identifier)

    def edit_draft(self, identifier: str | None = None, via: str = "double_click") -> None:
        if via == "button":
            self.select_row(identifier)
            try:
                btn = WebDriverWait(self.driver, 6, poll_frequency=0.2).until(
                    EC.element_to_be_clickable(self.OPEN_APPLICATION_BTN_LOCATOR)
                )
                self.click(btn)
            except TimeoutException:
                btn = self.find_by_label("Open Application") or self.find_by_label("Edit")
                if btn is None:
                    raise LookupError("Could not locate 'Open Application' or 'Edit' button on Draft toolbar.")
                self.click(btn)
            self.wait_for_page_load()
            self.wait_for_ajax_idle()
        else:
            self.double_click_row(identifier)

    def open_summary(self, identifier: str | None = None, via: str = "app_id") -> None:
        row = self._resolve_row(identifier)
        if via == "button":
            self.select_row(identifier)
            btns = self.visible_elements(*self.SUMMARY_BTN_LOCATOR)
            btn = btns[0] if btns else (self.find_by_label("Application Summary") or self.find_by_label("Summary"))
            if btn is None:
                raise LookupError("Could not find 'Application Summary' or 'Summary' button.")
            self.click(btn)
        else:
            links = [el for el in row.find_elements(By.CSS_SELECTOR, "a") if el.is_displayed() and el.text.strip()]
            if links:
                self.click(links[0])
            else:
                self.select_row(identifier)
                btns = self.visible_elements(*self.SUMMARY_BTN_LOCATOR)
                btn = btns[0] if btns else (self.find_by_label("Application Summary") or self.find_by_label("Summary"))
                if btn is None:
                    raise LookupError("No App ID link or Summary button found for the row.")
                self.click(btn)
        self.wait_for_page_load()
        self.wait_for_ajax_idle()

    # ------------------------------------------------------------------
    # Priority, Reminder, Reuse, Draft Delete, Claim/Unclaim, Bulk Submit
    # ------------------------------------------------------------------

    def is_row_priority(self, identifier: str) -> bool:
        row = self._resolve_row(identifier)
        return bool(row.find_elements(By.CSS_SELECTOR, self.PRIORITY_MARK_SELECTOR))

    def priority_row_count(self) -> int:
        """Number of visible rows marked as priority."""
        return sum(
            1 for tr in self._non_empty_rows() if tr.find_elements(By.CSS_SELECTOR, self.PRIORITY_MARK_SELECTOR)
        )

    def assert_all_rows_priority(self) -> int:
        """Assert at least one row is shown and every visible row is a priority application."""
        rows = self._non_empty_rows()
        if not rows:
            raise AssertionError("Priority filter returned zero rows.")
        for idx, tr in enumerate(rows, start=1):
            if not tr.find_elements(By.CSS_SELECTOR, self.PRIORITY_MARK_SELECTOR):
                raise AssertionError(f"Row {idx} is not a priority application: {tr.text}")
        return len(rows)

    def toggle_priority(self, identifier: str, mark: bool) -> tuple[bool, str]:
        """Select the row and click the toolbar 'Mark as Priority' button (it toggles the priority)."""
        if self.is_row_priority(identifier) == mark:
            return True, f"Priority already {'marked' if mark else 'unmarked'} for '{identifier}'."

        self.select_row(identifier)
        buttons = self.visible_elements(*self.PRIORITY_BTN_LOCATOR)
        button = buttons[0] if buttons else self.find_by_label("Mark as Priority")
        if button is None:
            raise LookupError("Could not locate the 'Mark as Priority' button.")

        try:
            return self.message_after(lambda: self.click(button), timeout=10)
        except TimeoutException:
            self.wait_for_ajax_idle()
            return True, "Priority state toggled."

    def is_row_reminder_set(self, identifier: str) -> bool:
        row = self._resolve_row(identifier)
        return bool(row.find_elements(By.CSS_SELECTOR, self.REMINDER_MARK_SELECTOR))

    def reminder_row_count(self) -> int:
        """Number of visible rows that have a reminder."""
        return sum(
            1 for tr in self._non_empty_rows() if tr.find_elements(By.CSS_SELECTOR, self.REMINDER_MARK_SELECTOR)
        )

    def assert_all_rows_reminder(self) -> int:
        """Assert at least one row is shown and every visible row has a reminder."""
        rows = self._non_empty_rows()
        if not rows:
            raise AssertionError("Reminder filter returned zero rows.")
        for idx, tr in enumerate(rows, start=1):
            if not tr.find_elements(By.CSS_SELECTOR, self.REMINDER_MARK_SELECTOR):
                raise AssertionError(f"Row {idx} has no reminder: {tr.text}")
        return len(rows)

    def _open_reminder_modal_via_dots(self, row: WebElement) -> bool:
        """Hover the row, click its 3-dot icon (hidden until hover); return True when the Set Reminder window opens."""
        dots = row.find_elements(By.CSS_SELECTOR, "i.dot-class")
        if not dots:
            return False
        ActionChains(self.driver).move_to_element(dots[0].find_element(By.XPATH, "../..")).perform()
        if dots[0].is_displayed():
            self.click(dots[0])
        else:
            self.driver.execute_script("arguments[0].click();", dots[0])
        try:
            WebDriverWait(self.driver, 4).until(
                lambda _d: self.driver.find_element(*self.DOT_MODAL_LOCATOR).is_displayed()
            )
            return True
        except TimeoutException:
            return False

    def _open_reminder_modal(self) -> WebElement:
        """Click toolbar 'Set Reminder' for the selected row and return the date/time input."""
        buttons = self.visible_elements(*self.REMINDER_BTN_LOCATOR)
        button = buttons[0] if buttons else self.find_by_label("Set Reminder")
        if button is None:
            raise LookupError("Could not locate the 'Set Reminder' button.")
        self.click(button)
        return WebDriverWait(self.driver, 10).until(
            lambda _d: (self.visible_elements(*self.REMINDER_INPUT_LOCATOR) or [None])[0]
        )

    def set_reminder(self, identifier: str, reminder_datetime: str) -> tuple[bool, str]:
        """Select the row, click toolbar 'Set Reminder', enter the date/time and save."""
        self.select_row(identifier)
        field = self._open_reminder_modal()
        self.safe_send_keys(field, reminder_datetime, clear=True)
        field.send_keys(Keys.TAB)

        def _save():
            self.click(self.driver.find_element(*self.REMINDER_SAVE_LOCATOR))

        return self.message_after(_save)

    def read_reminder_state(self, identifier: str) -> tuple[bool, str]:
        """Open the Set Reminder modal and return (has_reminder, previous_time_text), then close it.

        The modal fills 'Previous Time' / shows 'Remove Reminder' only when a reminder exists, and it may
        load a moment after opening, so wait briefly for either signal.
        """
        self.select_row(identifier)
        field = self._open_reminder_modal()

        def _state() -> tuple[bool, str]:
            prev = self.driver.find_element(By.ID, "prev-reminder-time").get_attribute("textContent") or ""
            prev = prev.replace("Previous Time:", "").strip()
            remove_shown = self.driver.find_element(By.ID, "remove-reminder-time").is_displayed()
            return (remove_shown or bool(prev)), prev

        try:
            WebDriverWait(self.driver, 5).until(lambda _d: _state()[0])
        except TimeoutException:
            pass
        has_reminder, prev_text = _state()

        cancel = field.find_element(
            By.XPATH,
            "ancestor::div[contains(@class,'modal')]//button[@data-dismiss='modal' and contains(@class,'bgm-gray')]",
        )
        self.click(cancel)
        WebDriverWait(self.driver, 5).until(lambda _d: not field.is_displayed())
        return has_reminder, prev_text

    def _reminder_remove_control(self) -> WebElement | None:
        """Return the visible 'Remove/Delete Reminder' control (modal button or menu item), if any."""
        shown = [el for el in self.driver.find_elements(By.ID, "remove-reminder-time") if el.is_displayed()]
        if shown:
            return shown[0]
        return self.find_by_label("Delete Reminder") or self.find_by_label("Remove Reminder")

    def delete_reminder(self, identifier: str) -> tuple[bool, str]:
        """Open the Set Reminder window (3 dots, else toolbar) and click 'Remove Reminder'."""
        self.select_row(identifier)
        row = self._resolve_row(identifier)
        via = "3 dots"
        if not self._open_reminder_modal_via_dots(row):
            # The 3-dot click can toggle the row selection, which hides the toolbar - select the row again.
            via = "toolbar 'Reminder Settings' (3 dots did not open the window)"
            self.select_row(identifier)
            self._open_reminder_modal()

        def _delete():
            control = WebDriverWait(self.driver, 10).until(lambda _d: self._reminder_remove_control())
            self.click(control)
            self.confirm_any(("yes", "ok", "delete", "confirm"))

        ok, message = self.message_after(_delete)
        return ok, f"{message} [opened via {via}]"

    def click_eform_reuse(self, identifier: str | None = None) -> None:
        if identifier:
            self.select_row(identifier)
        self.click_label("eForm Reuse")
        self.wait_for_page_load()
        self.wait_for_ajax_idle()

    def delete_selected_drafts(self) -> tuple[bool, str]:
        def _delete():
            btn = WebDriverWait(self.driver, 10, poll_frequency=0.2).until(
                lambda _d: self.find_by_label("Delete Application") or self.find_by_label("Delete")
            )
            self.click(btn)
            confirmed = self.confirm_any(("yes", "ok", "delete", "confirm"))
            if not confirmed and not self.accept_browser_alert(timeout=1):
                # Fallback when Chrome silently swallows the native click on the toolbar link
                self.driver.execute_script("arguments[0].click();", btn)
                if not self.confirm_any(("yes", "ok", "delete", "confirm"), timeout=5):
                    self.accept_browser_alert(timeout=1)

        return self.message_after(_delete)

    def claim_application(self, identifier: str | None = None) -> tuple[bool, str]:
        def _claim():
            self.double_click_row(identifier)
            self.confirm_any(("yes", "ok", "claim", "confirm"))

        return self.message_after(_claim)

    def unclaim_application(self, identifier: str, timeout: int = 10) -> tuple[bool, str]:
        """Select a claimed Inbox application, click the toolbar Unclaim action, and confirm."""
        self.select_row(identifier)

        def _unclaim() -> None:
            try:
                control = WebDriverWait(
                    self.driver,
                    timeout,
                    poll_frequency=0.2,
                    ignored_exceptions=(StaleElementReferenceException,),
                ).until(EC.element_to_be_clickable(self.UNCLAIM_BTN_LOCATOR))
            except TimeoutException as exc:
                raise AssertionError(
                    f"Unclaim button ('{self.UNCLAIM_BTN_LOCATOR[1]}') did not become clickable "
                    f"after selecting application '{identifier}'."
                ) from exc
            self.click(control)
            confirmed = self.confirm_any(("yes", "ok", "unclaim", "confirm"))
            if not confirmed:
                buttons = self.visible_elements(*self.UNCLAIM_BTN_LOCATOR)
                if buttons:
                    self.driver.execute_script("arguments[0].click();", buttons[0])
                self.confirm_any(("yes", "ok", "unclaim", "confirm"), timeout=5)

        return self.message_after(_unclaim)

    def preview_application(self, identifier: str | None = None, timeout: int = 10) -> str:
        """Select a row, click toolbar Preview, and read the eForm history (new tab or modal)."""
        self.select_row(identifier)
        handles_before = list(self.driver.window_handles)

        try:
            button = WebDriverWait(
                self.driver,
                timeout,
                poll_frequency=0.2,
                ignored_exceptions=(StaleElementReferenceException,),
            ).until(EC.element_to_be_clickable(self.PREVIEW_BTN_LOCATOR))
        except TimeoutException:
            button = self.find_by_label("Preview")
            if button is None:
                raise LookupError("Could not locate the 'Preview' button.")

        def _preview_opened(d) -> tuple[str, object] | None:
            new_handles = [h for h in d.window_handles if h not in handles_before]
            if new_handles:
                return ("tab", new_handles[-1])
            modals = self.visible_elements(*self.PREVIEW_MODAL_LOCATOR)
            if modals:
                return ("modal", modals[0])
            return None

        self.click(button)
        try:
            kind, target = WebDriverWait(self.driver, 2.5, poll_frequency=0.2).until(_preview_opened)
        except TimeoutException:
            # Fallback when Chrome silently swallows the native click on the toolbar link
            self.driver.execute_script("arguments[0].click();", button)
            kind, target = WebDriverWait(self.driver, timeout, poll_frequency=0.2).until(_preview_opened)

        if kind == "tab":
            self.driver.switch_to.window(target)
            self.wait_for_page_load()
            self.wait_for_ajax_idle()
            self.assert_accessible()
            if "e_form_history" not in (self.driver.current_url or "").lower():
                raise AssertionError(
                    f"Preview opened unexpected URL: '{self.driver.current_url}'."
                )
            return self.body_text().strip()

        self.wait_for_ajax_idle()
        return target.text.strip()

    def bulk_submit_selected(self, timeout: int = 30) -> tuple[bool, str]:
        """Click toolbar 'Bulk Submit', confirm the dialog, and wait for the bulk log summary."""
        try:
            bulk_btn = WebDriverWait(
                self.driver,
                10,
                poll_frequency=0.2,
                ignored_exceptions=(StaleElementReferenceException,),
            ).until(EC.element_to_be_clickable(self.BULK_SUBMIT_BTN_LOCATOR))
        except TimeoutException:
            bulk_btn = self.find_by_label("Bulk Submit") or self.find_by_label("Bulk Submission")
            if bulk_btn is None:
                raise LookupError("Could not locate the 'Bulk Submit' toolbar button.")

        self._install_notify_hook()
        self.click(bulk_btn)
        try:
            confirm_btn = WebDriverWait(self.driver, 2.5, poll_frequency=0.2).until(
                EC.element_to_be_clickable(self.BULK_CONFIRM_BTN_LOCATOR)
            )
        except TimeoutException:
            # Check if an error toast appeared (e.g. hold application not allowed)
            hooked = self._read_notify_hook()
            if hooked is not None:
                self._clear_notify_hook()
                return hooked
            # Fallback when Chrome silently swallows the native click on the toolbar link
            self.driver.execute_script("arguments[0].click();", bulk_btn)
            confirm_btn = WebDriverWait(self.driver, 8, poll_frequency=0.2).until(
                EC.element_to_be_clickable(self.BULK_CONFIRM_BTN_LOCATOR)
            )

        self.click(confirm_btn)
        try:
            WebDriverWait(self.driver, 2.0, poll_frequency=0.2).until(
                lambda d: bool(self.visible_elements(*self.BULK_MODAL_LOCATOR))
            )
        except TimeoutException:
            try:
                if confirm_btn.is_displayed():
                    self.driver.execute_script("arguments[0].click();", confirm_btn)
            except StaleElementReferenceException:
                pass

        def _bulk_done(d) -> tuple[bool, str] | None:
            hooked = self._read_notify_hook(d)
            if hooked is not None and not hooked[0]:
                return hooked
            els = d.find_elements(*self.BULK_SUMMARY_LOCATOR)
            if els:
                txt = (els[0].text or "").strip()
                m = re.search(
                    r"Total\s+Submitted\s*:\s*(\d+)\s*,\s*Success\s*:\s*(\d+)\s*,\s*Failed\s*:\s*(\d+)",
                    txt,
                    re.I,
                )
                if m:
                    total, succ, fail = int(m.group(1)), int(m.group(2)), int(m.group(3))
                    if total > 0 and (succ + fail) >= total:
                        if fail > 0:
                            reasons = [
                                (el.text or "").strip()
                                for el in d.find_elements(By.CSS_SELECTOR, "#bulk_submission_modal [class*='comment_']")
                                if (el.text or "").strip()
                            ]
                            if reasons:
                                txt = f"{txt} ({'; '.join(dict.fromkeys(reasons))})"
                        return (fail == 0 and succ == total), txt
            return None

        ok, summary = WebDriverWait(
            self.driver,
            timeout,
            poll_frequency=0.25,
            ignored_exceptions=(StaleElementReferenceException,),
        ).until(_bulk_done)
        self._clear_notify_hook()
        return ok, summary