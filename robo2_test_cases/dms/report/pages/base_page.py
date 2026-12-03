"""Reusable Selenium BasePage with fast explicit-wait & atomic-JS UI helpers."""
from __future__ import annotations

import re
import time

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select, WebDriverWait

POLL_INTERVAL = 0.15


class BasePage:
    """Base Page Object providing fast explicit-wait Selenium primitives."""

    BODY_LOCATOR = (By.TAG_NAME, "body")
    LOADING_INDICATORS_SELECTOR = ".dataTables_processing, .ant-spin-spinning, .loading-spinner"
    GATEWAY_ERROR_WORDS = (
        "502 bad gateway",
        "503 service temporarily unavailable",
        "504 gateway time-out",
        "504 gateway timeout",
    )

    def __init__(self, driver, wait: WebDriverWait):
        self.driver = driver
        self.wait = wait

    @staticmethod
    def normalize(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", (value or "").casefold()).strip()

    def fast_wait(self, timeout: float) -> WebDriverWait:
        return WebDriverWait(
            self.driver,
            timeout,
            poll_frequency=POLL_INTERVAL,
            ignored_exceptions=(StaleElementReferenceException,),
        )

    def safe_get(self, url: str, retries: int = 2) -> None:
        """Navigate to ``url`` and retry automatically on transient 502/503/504 gateway errors."""
        for attempt in range(retries + 1):
            self.driver.get(url)
            if attempt >= retries:
                return
            try:
                title_low = (self.driver.title or "").casefold()
                snippet_low = (
                    self.driver.execute_script(
                        "return document.body ? (document.body.innerText || '').slice(0, 300) : '';"
                    )
                    or ""
                ).casefold()
            except WebDriverException:
                return
            if any(w in title_low or w in snippet_low for w in self.GATEWAY_ERROR_WORDS):
                time.sleep(1.0 * (attempt + 1))
                continue
            return

    def wait_for_page_load(self, timeout: float = 15) -> None:
        """Wait until document.readyState is 'interactive' or 'complete'."""
        self.fast_wait(timeout).until(
            lambda d: d.execute_script("return document.readyState") in ("interactive", "complete")
        )

    def wait_for_ajax_idle(self, timeout: float = 10) -> None:
        """Wait until visible spinners, DataTables loaders, and jQuery AJAX calls finish."""
        def _is_idle(driver) -> bool:
            return bool(
                driver.execute_script(
                    "var spinSel = arguments[0];"
                    "function isVis(el) {"
                    "  if (!el || !el.getClientRects().length) return false;"
                    "  var st = window.getComputedStyle(el);"
                    "  return st.visibility !== 'hidden' && st.display !== 'none' && parseFloat(st.opacity || '1') > 0;"
                    "}"
                    "var spins = document.querySelectorAll(spinSel);"
                    "for (var s = 0; s < spins.length; s++) {"
                    "  if (isVis(spins[s])) return false;"
                    "}"
                    "var els = document.querySelectorAll('[style*=\"--datatable-loading-index\"]');"
                    "for (var i = 0; i < els.length; i++) {"
                    "  var v = parseInt(els[i].style.getPropertyValue('--datatable-loading-index'), 10);"
                    "  if (!isNaN(v) && v > 0) return false;"
                    "}"
                    "return !window.jQuery || window.jQuery.active === 0;",
                    self.LOADING_INDICATORS_SELECTOR,
                )
            )

        try:
            self.fast_wait(timeout).until(_is_idle)
        except TimeoutException:
            pass

    def body_text(self) -> str:
        try:
            return self.driver.execute_script(
                "return document.body ? (document.body.innerText || '') : '';"
            ) or ""
        except WebDriverException:
            try:
                return self.driver.find_element(*self.BODY_LOCATOR).text
            except StaleElementReferenceException:
                return self.driver.find_element(*self.BODY_LOCATOR).text

    def visible_elements(self, by: By, selector: str) -> list:
        """Return visible elements matching ``(by, selector)`` in a single JS round-trip."""
        if by == By.CSS_SELECTOR:
            try:
                res = self.driver.execute_script(
                    "var nodes = document.querySelectorAll(arguments[0]);"
                    "var out = [];"
                    "for (var i = 0; i < nodes.length; i++) {"
                    "  var el = nodes[i];"
                    "  if (!el.getClientRects().length) continue;"
                    "  var st = window.getComputedStyle(el);"
                    "  if (st.visibility !== 'hidden' && st.display !== 'none') out.push(el);"
                    "}"
                    "return out;",
                    selector,
                )
                return list(res or [])
            except WebDriverException:
                pass

        raw = self.driver.find_elements(by, selector)
        if not raw:
            return []
        try:
            res = self.driver.execute_script(
                "return arguments[0].filter(function(el) {"
                "  if (!el || !el.getClientRects().length) return false;"
                "  var st = window.getComputedStyle(el);"
                "  return st.visibility !== 'hidden' && st.display !== 'none';"
                "});",
                raw,
            )
            return list(res or [])
        except WebDriverException:
            found = []
            for element in raw:
                try:
                    if element.is_displayed():
                        found.append(element)
                except StaleElementReferenceException:
                    continue
            return found

    def dismiss_transient_banners(self) -> None:
        """Dismiss floating toast/alert close buttons that may overlap toolbar controls."""
        try:
            self.driver.execute_script(
                "document.querySelectorAll('[data-notify] .close, .alert .close, button[data-dismiss=\"alert\"]').forEach(function(b) {"
                "  if (b.getClientRects().length) b.click();"
                "});"
            )
        except WebDriverException:
            pass

    def click(self, element) -> None:
        self.fast_wait(10).until(lambda _driver: element.is_displayed() and element.is_enabled())
        self.driver.execute_script("arguments[0].scrollIntoView({block:'center', inline:'nearest'});", element)
        try:
            element.click()
        except (ElementClickInterceptedException, ElementNotInteractableException):
            self.dismiss_transient_banners()
            try:
                element.click()
            except (ElementClickInterceptedException, ElementNotInteractableException):
                self.driver.execute_script("arguments[0].click();", element)

    def set_value(self, element, value: str) -> None:
        self.driver.execute_script("arguments[0].scrollIntoView({block:'center', inline:'nearest'});", element)
        if element.tag_name.lower() == "select":
            Select(element).select_by_visible_text(value)
            return
        element.click()
        element.send_keys(Keys.CONTROL, "a")
        element.send_keys(value)

    def find_labeled_field(self, label_text: str):
        """Locate a visible input/select/textarea matching ``label_text`` in one JS query."""
        wanted = self.normalize(label_text)
        el = self.driver.execute_script(
            "var wanted = arguments[0];"
            "function norm(s) { return (s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim(); }"
            "function isVis(e) {"
            "  if (!e || e.disabled || !e.getClientRects().length) return false;"
            "  var st = window.getComputedStyle(e);"
            "  return st.visibility !== 'hidden' && st.display !== 'none';"
            "}"
            "var best = null, bestScore = 0;"
            "var fields = document.querySelectorAll(\"input:not([type='hidden']), textarea, select, [role='combobox']\");"
            "for (var i = 0; i < fields.length; i++) {"
            "  var f = fields[i];"
            "  if (!isVis(f)) continue;"
            "  var desc = norm([f.placeholder, f.name, f.id, f.getAttribute('aria-label'), f.title].join(' '));"
            "  var score = (desc === wanted) ? 4 : ((wanted && desc.indexOf(wanted) !== -1) ? 3 : 0);"
            "  if (!score && f.id) {"
            "    var lbls = document.querySelectorAll('label[for=\"' + CSS.escape(f.id) + '\"]');"
            "    var ltxt = norm(Array.from(lbls).map(function(l){return l.textContent;}).join(' '));"
            "    score = (ltxt === wanted) ? 4 : ((wanted && ltxt.indexOf(wanted) !== -1) ? 3 : 0);"
            "  }"
            "  if (score > bestScore) { bestScore = score; best = f; }"
            "}"
            "if (best) return best;"
            "var labels = document.querySelectorAll('label');"
            "for (var j = 0; j < labels.length; j++) {"
            "  var lbl = labels[j];"
            "  if (!wanted || norm(lbl.textContent).indexOf(wanted) === -1) continue;"
            "  var forId = lbl.getAttribute('for');"
            "  if (forId) {"
            "    var byId = document.getElementById(forId);"
            "    if (byId && isVis(byId)) return byId;"
            "  }"
            "  var container = lbl.parentElement;"
            "  if (container) {"
            "    var inner = container.querySelector(\"input:not([type='hidden']), select, textarea\");"
            "    if (inner && isVis(inner)) return inner;"
            "  }"
            "}"
            "return null;",
            wanted,
        )
        if el is not None:
            return el
        raise LookupError(f"Could not locate a visible field labelled '{label_text}'.")

    def apply_form(self, fallback_field=None) -> None:
        """Click the primary Search/Filter/Apply/Submit button in a single JS lookup."""
        button = self.driver.execute_script(
            "var words = {'search':1, 'filter':1, 'apply':1, 'show':1, 'submit':1, 'generate':1};"
            "function norm(s) { return (s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim(); }"
            "var btns = document.querySelectorAll(\"button, input[type='submit'], input[type='button'], a.btn, button.btn\");"
            "for (var i = 0; i < btns.length; i++) {"
            "  var b = btns[i];"
            "  if (b.disabled || !b.getClientRects().length) continue;"
            "  var st = window.getComputedStyle(b);"
            "  if (st.visibility === 'hidden' || st.display === 'none') continue;"
            "  var lbl = norm(b.textContent || b.value || b.getAttribute('aria-label') || '');"
            "  if (words[lbl]) return b;"
            "  var parts = lbl.split(' ');"
            "  for (var p = 0; p < parts.length; p++) { if (words[parts[p]]) return b; }"
            "}"
            "return null;"
        )
        if button is not None:
            self.click(button)
            return
        if fallback_field is not None:
            fallback_field.send_keys(Keys.ENTER)
            return
        raise LookupError("No visible Search/Filter/Apply button was found on the page.")
