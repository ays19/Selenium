"""Page Object for Workflow User Reassign management (/workflow/manage_process/reassign)."""
from __future__ import annotations

from typing import Sequence

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from .base_page import BasePage


class ReassignPage(BasePage):
    """Encapsulates searching and reassigning pending Workflow applications on /workflow/manage_process/reassign."""

    TABLE_LOCATOR = (By.ID, "reassign")
    TABLE_ROWS_LOCATOR = (By.CSS_SELECTOR, "#reassign tbody tr")
    REASSIGN_BTN_LOCATOR = (By.ID, "reassign_btn")
    MODAL_LOCATOR = (By.ID, "reassign_user_modal")
    USER_SELECT_OPTIONS_CSS = "#select_user_report option"
    SUBMIT_BTN_LOCATOR = (By.ID, "submit_reassign")
    SEARCH_INPUT_SELECTORS = (
        "input.search_in_table",
        "input[placeholder*='Search by App ID' i]",
        ".dataTables_filter input",
        "input[type='search']",
    )
    EMPTY_ROW_MARKERS = ("no data", "no matching", "loading")

    def open_reassign_page(
        self,
        base_url: str,
        route: str = "/workflow/manage_process/reassign",
    ) -> None:
        base = base_url.rstrip("/")
        path = route if route.startswith("/") else f"/{route}"
        self.open_url(f"{base}{path}")
        self.assert_accessible()
        WebDriverWait(self.driver, 15).until(
            lambda _d: bool(self.visible_elements(*self.TABLE_LOCATOR))
        )
        self._wait_table_loaded()

    def _wait_table_loaded(self, timeout: int = 15) -> None:
        def _ready(d) -> bool:
            if self.visible_elements(By.CSS_SELECTOR, ".dataTables_processing"):
                return False
            has_dt_data = d.execute_script(
                "if (window.jQuery && jQuery.fn.DataTable && "
                "jQuery.fn.DataTable.isDataTable('#reassign')) {"
                "  return jQuery('#reassign').DataTable().rows().data().length > 0;"
                "}"
                "return false;"
            )
            if has_dt_data:
                return True
            for row in self.driver.find_elements(*self.TABLE_ROWS_LOCATOR):
                low = " ".join((row.text or "").split()).casefold()
                if any(m in low for m in ("no data", "no matching")):
                    return True
            return False

        try:
            WebDriverWait(self.driver, timeout, poll_frequency=0.2).until(_ready)
        except TimeoutException:
            print(f"   [Debug] ReassignPage._wait_table_loaded timed out after {timeout}s")
        self.wait_for_ajax_idle(timeout=5)

    def find_row(self, app_id: str) -> WebElement | None:
        target = str(app_id).strip().casefold()
        for row in self.driver.find_elements(*self.TABLE_ROWS_LOCATOR):
            try:
                if not row.is_displayed():
                    continue
                low = " ".join((row.text or "").split()).casefold()
                if not low or any(marker in low for marker in self.EMPTY_ROW_MARKERS):
                    continue
                if target in low:
                    return row
            except StaleElementReferenceException:
                continue
        return None

    def _search_box(self) -> WebElement:
        for css in self.SEARCH_INPUT_SELECTORS:
            elems = self.visible_elements(By.CSS_SELECTOR, css)
            if elems:
                return elems[0]
        raise LookupError("Search input box was not found on the User Reassign page.")

    def search(self, term: str) -> None:
        box = self._search_box()
        self.safe_send_keys(box, term, clear=True)
        box.send_keys(Keys.ENTER)
        self._wait_table_loaded()

    def _select_row(self, app_id: str) -> None:
        row = self.find_row(app_id)
        if row is None:
            raise AssertionError(f"Application row '{app_id}' disappeared before selection.")
        tds = row.find_elements(By.TAG_NAME, "td")
        click_target = tds[2] if len(tds) > 2 else (tds[1] if len(tds) > 1 else row)
        self.click(click_target)

        row = self.find_row(app_id)
        if row is not None and "selected" in (row.get_attribute("class") or "").split():
            return

        if row is not None:
            self.driver.execute_script(
                """
                var row = arguments[0];
                if (window.jQuery && jQuery.fn.DataTable) {
                    var dt = jQuery('#reassign').DataTable();
                    dt.$('tr.selected').removeClass('selected');
                    row.classList.add('selected');
                    if (typeof DTShowHidePopUp === 'function') {
                        DTShowHidePopUp(true);
                    }
                } else {
                    row.classList.add('selected');
                }
                """,
                row,
            )

    def reassign_application(
        self,
        app_id: str,
        target_usernames: str | Sequence[str],
        timeout: int = 15,
    ) -> tuple[bool, str]:
        targets = (
            [target_usernames]
            if isinstance(target_usernames, str)
            else list(target_usernames)
        )
        targets = [t.strip() for t in targets if t and t.strip()]
        if not targets:
            return False, "At least one target username is required for reassignment."

        row = self.find_row(app_id)
        if row is None:
            self.search(app_id)
            row = self.find_row(app_id)
        if row is None:
            return False, f"Application '{app_id}' was not found on User Reassign page."

        self._select_row(app_id)

        reassign_btn = WebDriverWait(self.driver, timeout).until(
            EC.element_to_be_clickable(self.REASSIGN_BTN_LOCATOR)
        )
        self.click(reassign_btn)

        def _loaded_options(d) -> list[tuple[str, str]] | None:
            if not self.visible_elements(*self.MODAL_LOCATOR):
                return None
            raw = d.execute_script(
                """
                var opts = document.querySelectorAll('#select_user_report option');
                var out = [];
                for (var i = 0; i < opts.length; i++) {
                    var val = (opts[i].value || '').trim();
                    var txt = (opts[i].textContent || '').trim();
                    if (val && val !== 'all') {
                        out.push([val, txt]);
                    }
                }
                return out;
                """
            )
            return [(str(v), str(t)) for v, t in raw] if raw else None

        options = WebDriverWait(self.driver, timeout).until(_loaded_options)

        matched_val = ""
        matched_text = ""
        for target in targets:
            needle = f"({target.casefold()})"
            for val, txt in options:
                if needle in txt.casefold():
                    matched_val = val
                    matched_text = txt
                    break
            if matched_val:
                break

        if not matched_val:
            close_btns = self.visible_elements(
                By.CSS_SELECTOR,
                "#reassign_user_modal button[data-dismiss='modal'], #reassign_user_modal .close",
            )
            if close_btns:
                self.click(close_btns[0])
            return (
                False,
                f"None of {targets} is assignable for '{app_id}'. "
                f"Assignable users: {[txt for _, txt in options]}",
            )

        selected_val = self.driver.execute_script(
            """
            var val = arguments[0];
            var $sel = $('#select_user_report');
            $sel.selectpicker('val', val).trigger('change');
            return $sel.val();
            """,
            matched_val,
        )
        if str(selected_val or "").strip() != matched_val:
            raise AssertionError(
                f"Failed to select reassign user '{matched_text}' "
                f"(expected value '{matched_val}', got '{selected_val}')."
            )

        def _act() -> None:
            btn = WebDriverWait(self.driver, timeout).until(
                EC.element_to_be_clickable(self.SUBMIT_BTN_LOCATOR)
            )
            self.click(btn)

        ok, message = self.message_after(_act, timeout=timeout)
        try:
            WebDriverWait(self.driver, 6).until(
                lambda _d: not self.visible_elements(*self.MODAL_LOCATOR)
            )
        except TimeoutException:
            pass
        self._wait_table_loaded()
        return ok, f"Reassigned to '{matched_text}': {message}"
