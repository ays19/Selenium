"""Page Object for Robo2mation Global Search scoped to Workflow (WF-TC244 to WF-TC247)."""
from __future__ import annotations

from selenium.common.exceptions import (
    ElementNotInteractableException,
    TimeoutException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import WebDriverWait

from .base_page import BasePage


class GlobalSearchPage(BasePage):
    """Encapsulates opening Global Search, searching by App ID/eForm field, and clicking 'Workflow'."""

    SEARCH_TRIGGER_SELECTORS = (
        "#search_icon",
        "#global_search_btn",
        "a[data-target='#search_modal']",
        "button[data-target='#search_modal']",
        "a[title*='Global Search' i]",
        "i.fa-search",
        ".global-search-icon",
    )
    WORKFLOW_TAB_BUTTON_LOCATOR = (By.CSS_SELECTOR, "button.tab-btn[title='WORKFLOW']")
    SEARCH_INPUT_SELECTORS = (
        "#search_text",
        "#global_search_input",
        "input[placeholder*='Search' i]",
        "input[type='search']",
    )
    RESULT_CONTAINERS = (
        "#search_history_content",
        "#search_result_list_group",
        "#workflow_search_results",
        "#search_modal table tbody",
        ".search-results",
    )

    def open_global_search(self) -> None:
        if self.visible_elements(By.CSS_SELECTOR, "#search_text"):
            return
        for css in self.SEARCH_TRIGGER_SELECTORS:
            found = self.visible_elements(By.CSS_SELECTOR, css)
            if found:
                self.click(found[0])
                self.wait_for_ajax_idle(timeout=5)
                return

    def _find_search_input(self) -> WebElement:
        for css in self.SEARCH_INPUT_SELECTORS:
            elems = self.visible_elements(By.CSS_SELECTOR, css)
            if elems:
                return elems[0]
        raise LookupError("Global search input field was not found.")

    def _close_search_modal_if_open(self) -> None:
        modals = self.visible_elements(By.CSS_SELECTOR, "#search_modal.in, #search_modal.show, #search_modal")
        if not modals:
            return
        cancel_btns = [
            b for b in modals[0].find_elements(By.CSS_SELECTOR, "button[data-dismiss='modal'], .close, button")
            if b.is_displayed() and ("cancel" in (b.text or "").lower() or b.get_attribute("data-dismiss") == "modal")
        ]
        if cancel_btns:
            self.click(cancel_btns[0])
        else:
            self.driver.execute_script("if (window.jQuery) { window.jQuery('#search_modal').modal('hide'); }")
        try:
            WebDriverWait(self.driver, 4, poll_frequency=0.15).until(
                lambda _d: not self.visible_elements(By.CSS_SELECTOR, "#search_modal")
            )
        except TimeoutException:
            self.driver.execute_script("if (window.jQuery) { window.jQuery('#search_modal').modal('hide'); }")

    def _select_workflow_tab(self) -> None:
        tab_btns = self.visible_elements(*self.WORKFLOW_TAB_BUTTON_LOCATOR)
        wf_btn = tab_btns[0] if tab_btns else self.find_by_label("Workflow")
        if wf_btn is None:
            raise LookupError("Global Search 'Workflow' tab button was not found.")
        if "active" not in (wf_btn.get_attribute("class") or "").split():
            self.click(wf_btn)
            try:
                WebDriverWait(self.driver, 3, poll_frequency=0.1).until(
                    lambda _d: "active" in (wf_btn.get_attribute("class") or "").split()
                )
            except TimeoutException:
                self.driver.execute_script("arguments[0].click();", wf_btn)
            self.wait_for_ajax_idle(timeout=5)

    def search_workflow(self, query: str) -> list[str]:
        self._close_search_modal_if_open()
        self.open_global_search()
        self._select_workflow_tab()
        box = self._find_search_input()
        typed_ok = False
        try:
            self.safe_send_keys(box, query, clear=True)
            typed_ok = (box.get_attribute("value") or "").strip() == query.strip()
        except ElementNotInteractableException:
            typed_ok = False
        if not typed_ok:
            self.driver.execute_script(
                "arguments[0].value = arguments[1];"
                "arguments[0].dispatchEvent(new Event('input', {bubbles: true}));",
                box,
                query,
            )
            self.driver.execute_script(
                "if (window.jQuery) { "
                "  var ev = window.jQuery.Event('keyup', {which: 13, keyCode: 13}); "
                "  window.jQuery(arguments[0]).trigger(ev); "
                "}",
                box,
            )
        else:
            box.send_keys(Keys.ENTER)
        self.wait_for_ajax_idle()
        return self.get_result_texts()

    def get_result_texts(self, timeout: int = 8, require_container: bool = False) -> list[str]:
        def _collect(_d) -> tuple[bool, list[str]] | None:
            container_seen = False
            for css in self.RESULT_CONTAINERS:
                for container in self.visible_elements(By.CSS_SELECTOR, css):
                    container_seen = True
                    items = [
                        el.text.strip()
                        for el in container.find_elements(By.CSS_SELECTOR, "a, tr, li, .search-item, .card")
                        if el.is_displayed() and el.text.strip()
                    ]
                    if items:
                        return True, items
                    txt = container.text.strip()
                    if txt:
                        return True, [txt]
            # Wait until AJAX finishes before concluding a visible container is legitimately empty
            if container_seen:
                try:
                    idle = bool(self.driver.execute_script("return !window.jQuery || window.jQuery.active === 0;"))
                except Exception:
                    idle = True
                if idle:
                    return True, []
            return None

        try:
            _seen, items = self.fast_wait(timeout).until(_collect)
            return items
        except TimeoutException as exc:
            if require_container:
                raise AssertionError(
                    f"Workflow Global Search result container did not render within {timeout}s."
                ) from exc
            return []

    def assert_result_contains(self, expected: str, retries: int = 2) -> list[str]:
        needle = expected.strip().casefold()
        results: list[str] = []
        for attempt in range(max(1, retries)):
            results = self.get_result_texts(require_container=True)
            if any(needle in item.casefold() for item in results):
                return results
            if attempt + 1 < retries:
                # Re-run the search once after a brief pause in case search indexing lagged behind creation
                import time
                time.sleep(1.5)
                self.search_workflow(expected)
        raise AssertionError(
            f"Expected '{expected}' in Workflow Global Search results, got: {results}"
        )

    def assert_result_not_contains(self, unexpected: str) -> list[str]:
        results = self.get_result_texts(require_container=True)
        needle = unexpected.strip().casefold()
        if any(needle in item.casefold() for item in results):
            raise AssertionError(
                f"Unexpected '{unexpected}' appeared in Workflow Global Search results: {results}"
            )
        return results
