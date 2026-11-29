"""Page Object for Robo2mation Global Search scoped to Workflow (WF-TC244 to WF-TC247)."""
from __future__ import annotations

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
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

    def search_workflow(self, query: str) -> list[str]:
        self.open_global_search()
        box = self._find_search_input()
        self.safe_send_keys(box, query, clear=True)
        box.send_keys(Keys.ENTER)
        self.wait_for_ajax_idle()

        tab_btns = self.visible_elements(*self.WORKFLOW_TAB_BUTTON_LOCATOR)
        wf_btn = tab_btns[0] if tab_btns else self.find_by_label("Workflow")
        if wf_btn is not None:
            self.click(wf_btn)
            self.wait_for_ajax_idle()

        return self.get_result_texts()

    def get_result_texts(self, timeout: int = 8) -> list[str]:
        def _collect(_d) -> list[str] | None:
            for css in self.RESULT_CONTAINERS:
                for container in self.visible_elements(By.CSS_SELECTOR, css):
                    items = [
                        el.text.strip()
                        for el in container.find_elements(By.CSS_SELECTOR, "a, tr, li, .search-item, .card")
                        if el.is_displayed() and el.text.strip()
                    ]
                    if items:
                        return items
                    txt = container.text.strip()
                    if txt:
                        return [txt]
            return None

        try:
            return WebDriverWait(
                self.driver,
                timeout,
                ignored_exceptions=(StaleElementReferenceException,),
            ).until(_collect) or []
        except TimeoutException:
            return []

    def assert_result_contains(self, expected: str) -> list[str]:
        results = self.get_result_texts()
        needle = expected.strip().casefold()
        if not any(needle in item.casefold() for item in results):
            raise AssertionError(
                f"Expected '{expected}' in Workflow Global Search results, got: {results}"
            )
        return results

    def assert_result_not_contains(self, unexpected: str) -> list[str]:
        results = self.get_result_texts()
        needle = unexpected.strip().casefold()
        if any(needle in item.casefold() for item in results):
            raise AssertionError(
                f"Unexpected '{unexpected}' appeared in Workflow Global Search results: {results}"
            )
        return results
