"""Reusable Selenium BasePage with explicit-wait UI primitives for Workflow."""
from __future__ import annotations

import os
from pathlib import Path
import re
import time

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    NoAlertPresentException,
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait


class SetupError(RuntimeError):
    """Raised when test prerequisites or setup data cannot be prepared."""


class BasePage:
    """Base Page Object providing shared explicit waits, clicks, modals, forms, and download helpers."""

    BODY_LOCATOR = (By.TAG_NAME, "body")
    FILE_INPUT_LOCATOR = (By.CSS_SELECTOR, "input[type='file']")
    FIELD_CANDIDATES_LOCATOR = (
        By.CSS_SELECTOR,
        "input:not([type='hidden']), textarea, select, [role='combobox']",
    )
    LABEL_ELEMENTS_LOCATOR = (By.XPATH, "//label")
    LOADING_INDICATORS_SELECTOR = (
        ".dataTables_processing, .ant-spin-spinning, .loading-spinner, "
        "#loading, .page-loader, .blockUI"
    )
    MESSAGE_BOX_SELECTOR = (
        ".toast, .alert, .swal2-popup, .swal2-modal, [role='alert'], .snackbar, "
        ".Toastify__toast, .mat-snack-bar-container, .ant-message, .growl-animated, "
        "[data-notify], [data-growl='container']"
    )
    TRANSIENT_TOAST_SELECTOR = (
        ".toast, .swal2-popup, .swal2-modal, .snackbar, .Toastify__toast, "
        ".mat-snack-bar-container, .ant-message, .growl-animated, "
        "[data-notify], [data-growl='container']"
    )
    MODAL_XPATH = (
        "//div[contains(concat(' ', normalize-space(@class), ' '), ' modal ') "
        "and (contains(concat(' ', normalize-space(@class), ' '), ' in ') or contains(@class, 'show'))]"
    )
    CLICKABLE_TAGS = "self::a or self::button or self::i or self::span or self::li or self::label or self::td or self::div"
    LOWER_EXPR = "translate({0}, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ-_', 'abcdefghijklmnopqrstuvwxyz  ')"
    FOLLOWING_FIELD_XPATH = (
        "following::*[(self::input or self::textarea or self::select) "
        "and not(ancestor::*[contains(@class, 'bs-searchbox')]) "
        "and not(contains(@class, 'select2-search__field'))][1]"
    )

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
    SUCCESS_WORDS = (
        "success",
        "submitted",
        "approved",
        "rechecked",
        "reviewed",
        "rejected",
        "claimed",
        "unclaimed",
        "saved",
        "deleted",
        "created",
        "updated",
        "sent",
        "escalated",
        "completed",
        "added",
        "assigned",
        "revoked",
        "removed",
        "downloaded",
    )
    ERROR_WORDS = (
        "error",
        "failed",
        "required",
        "already exists",
        "invalid",
        "cannot",
        "can not",
        "something went wrong",
        "not allowed",
        "unsuccessful",
        "not success",
        "could not",
        "unable to",
        "permission denied",
        "access denied",
    )

    def __init__(self, driver: WebDriver, wait: WebDriverWait):
        self.driver = driver
        self.wait = wait

    # ------------------------------------------------------------------
    # Text, Normalization & Page Wait Primitives
    # ------------------------------------------------------------------

    @staticmethod
    def normalize(value: str | None) -> str:
        return re.sub(r"[^a-z0-9]+", " ", (value or "").casefold()).strip()

    @staticmethod
    def clean(text: str | None) -> str:
        return re.sub(r"[*:]", "", text or "").strip().lower()

    @staticmethod
    def xpath_text(text: str) -> str:
        """Safely quote text for an XPath expression, including apostrophes."""
        text = str(text)
        if "'" not in text:
            return f"'{text}'"
        if '"' not in text:
            return f'"{text}"'
        parts = text.split("'")
        return "concat(" + ", \"'\", ".join(f"'{part}'" for part in parts) + ")"

    def open_url(self, url: str) -> None:
        self.driver.get(url)
        self.wait_for_page_load()

    def wait_for_page_load(self) -> None:
        self.wait.until(lambda d: d.execute_script("return document.readyState") == "complete")

    def wait_for_ajax_idle(self, timeout: int = 8) -> None:
        """Wait until visible spinners, DataTables loaders, and jQuery AJAX calls finish."""
        def _is_idle(d: WebDriver) -> bool:
            try:
                return bool(
                    d.execute_script(
                        """
                        var loaders = document.querySelectorAll(arguments[0]);
                        for (var i = 0; i < loaders.length; i++) {
                            var st = window.getComputedStyle(loaders[i]);
                            if (st && st.display !== 'none' && st.visibility !== 'hidden'
                                && (loaders[i].offsetWidth > 0 || loaders[i].offsetHeight > 0)) {
                                return false;
                            }
                        }
                        var els = document.querySelectorAll('[style*="--datatable-loading-index"]');
                        for (var j = 0; j < els.length; j++) {
                            var v = parseInt(els[j].style.getPropertyValue('--datatable-loading-index'), 10);
                            if (!isNaN(v) && v > 0) return false;
                        }
                        return !window.jQuery || window.jQuery.active === 0;
                        """,
                        self.LOADING_INDICATORS_SELECTOR,
                    )
                )
            except Exception:
                return True

        try:
            WebDriverWait(self.driver, timeout, poll_frequency=0.2).until(_is_idle)
        except TimeoutException:
            print(f"   [Debug] wait_for_ajax_idle timed out after {timeout}s on {self.driver.current_url}")

    def body_text(self) -> str:
        for _ in range(3):
            try:
                return self.driver.find_element(*self.BODY_LOCATOR).text
            except StaleElementReferenceException:
                continue
        return ""

    def visible_elements(self, by: str, selector: str, root: WebElement | None = None) -> list[WebElement]:
        scope = root if root is not None else self.driver
        found: list[WebElement] = []
        for elem in scope.find_elements(by, selector):
            try:
                if elem.is_displayed():
                    found.append(elem)
            except StaleElementReferenceException:
                continue
        return found

    def wait_for_text(self, text: str, timeout: int = 10) -> bool:
        target = text.casefold()
        try:
            WebDriverWait(self.driver, timeout).until(
                lambda _d: target in self.body_text().casefold()
            )
            return True
        except TimeoutException:
            return False

    def assert_accessible(self) -> None:
        self.wait_for_page_load()
        low = self.body_text().casefold()
        for word in self.SERVER_ERROR_WORDS:
            if word in low:
                raise AssertionError(f"Server error page detected ('{word}').")
        for word in self.ACCESS_DENIED_WORDS:
            if word in low:
                raise AssertionError(f"Unexpected access denied message ('{word}').")

    def assert_denied(self) -> None:
        self.wait_for_page_load()
        low = self.body_text().casefold()
        if not any(word in low for word in self.ACCESS_DENIED_WORDS):
            raise AssertionError("Expected an access denied / permission error message, but none appeared.")

    # ------------------------------------------------------------------
    # Click, Double-Click & Label Lookup
    # ------------------------------------------------------------------

    def click(self, element: WebElement) -> None:
        self.wait.until(lambda _d: element.is_displayed() and element.is_enabled())
        self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
        try:
            element.click()
        except (ElementClickInterceptedException, ElementNotInteractableException):
            self.driver.execute_script("arguments[0].click();", element)

    def double_click(self, element: WebElement) -> None:
        self.wait.until(lambda _d: element.is_displayed())
        self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
        ActionChains(self.driver).double_click(element).perform()

    def safe_send_keys(self, element: WebElement, text: str, clear: bool = True) -> None:
        self.wait.until(lambda _d: element.is_displayed() and element.is_enabled())
        self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
        try:
            element.click()
        except (ElementClickInterceptedException, ElementNotInteractableException):
            self.driver.execute_script("arguments[0].focus();", element)
        if clear:
            element.send_keys(Keys.CONTROL, "a")
            element.send_keys(Keys.BACKSPACE)
        element.send_keys(text)

    def _label_predicate(self, label: str, exact: bool) -> str:
        text = label.lower().replace("-", " ").replace("_", " ").strip()
        fields = [
            self.LOWER_EXPR.format("normalize-space(.)"),
            self.LOWER_EXPR.format("normalize-space(@title)"),
            self.LOWER_EXPR.format("normalize-space(@data-original-title)"),
            self.LOWER_EXPR.format("normalize-space(@aria-label)"),
            self.LOWER_EXPR.format("normalize-space(@value)"),
        ]
        if exact:
            return "[" + " or ".join(f"{f} = {self.xpath_text(text)}" for f in fields) + "]"
        return "[" + " or ".join(f"contains({f}, {self.xpath_text(text)})" for f in fields) + "]"

    def find_by_label(self, label: str, root: WebElement | None = None, slack: int = 25) -> WebElement | None:
        """Find first visible clickable control matching label, prioritizing open modals."""
        scopes = [None] if root is not None else [self.MODAL_XPATH, ""]
        for scope in scopes:
            for exact in (True, False):
                try:
                    if root is not None:
                        candidates = root.find_elements(
                            By.XPATH, f".//*[{self.CLICKABLE_TAGS}]{self._label_predicate(label, exact)}"
                        )
                    else:
                        candidates = self.driver.find_elements(
                            By.XPATH, f"{scope}//*[{self.CLICKABLE_TAGS}]{self._label_predicate(label, exact)}"
                        )
                except StaleElementReferenceException:
                    continue
                for elem in candidates:
                    try:
                        if elem.is_displayed() and len(elem.text.strip()) <= len(label) + slack:
                            return elem
                    except StaleElementReferenceException:
                        continue
        return None

    def _retry_lookup(self, lookup_fn, action_fn, timeout: int = 10):
        for attempt in range(3):
            try:
                element = WebDriverWait(
                    self.driver,
                    timeout,
                    ignored_exceptions=(NoSuchElementException, StaleElementReferenceException),
                ).until(lookup_fn)
                return action_fn(element)
            except StaleElementReferenceException:
                if attempt == 2:
                    raise
        return None

    def click_label(self, label: str, root: WebElement | None = None, slack: int = 25) -> WebElement:
        element = self._retry_lookup(
            lambda _d: self.find_by_label(label, root=root, slack=slack),
            lambda el: (self.click(el), el)[1],
        )
        if element is None:
            raise LookupError(f"Could not find clickable control '{label}'.")
        return element

    # ------------------------------------------------------------------
    # Popups, SweetAlert2, Toasts & Native Alerts
    # ------------------------------------------------------------------

    def popup_text(self) -> str:
        boxes = []
        for elem in self.visible_elements(By.CSS_SELECTOR, self.MESSAGE_BOX_SELECTOR):
            txt = elem.text.strip()
            if txt:
                boxes.append(txt)
        return " | ".join(boxes)

    @staticmethod
    def _is_swal_prompt(elem: WebElement) -> bool:
        return any(
            el.is_displayed()
            for el in elem.find_elements(By.CSS_SELECTOR, ".swal2-cancel, .swal2-question")
        )

    def _visible_message_boxes(self, driver: WebDriver | None = None) -> list[tuple[bool, bool, str]]:
        drv = driver or self.driver
        boxes: list[tuple[bool, bool, str]] = []
        for elem in drv.find_elements(By.CSS_SELECTOR, self.MESSAGE_BOX_SELECTOR):
            try:
                if not elem.is_displayed():
                    continue
                cls = (elem.get_attribute("class") or "").lower()
                is_swal = ("swal2-modal" in cls) or ("swal2-popup" in cls)
                if is_swal:
                    if self._is_swal_prompt(elem):
                        continue
                    parts = [
                        part.text.strip()
                        for part in elem.find_elements(
                            By.CSS_SELECTOR, "h2, .swal2-title, .swal2-content, #swal2-content"
                        )
                        if part.is_displayed() and part.text.strip()
                    ]
                    txt = " ".join(parts) if parts else elem.text.strip()
                else:
                    txt = elem.text.strip()
                if not txt:
                    continue
                is_danger = any(
                    c in cls for c in ("alert-danger", "toast-error", "has-error", "alert-warning", "toast-warning")
                ) or any(
                    ic.is_displayed() for ic in elem.find_elements(By.CSS_SELECTOR, ".swal2-error, .swal2-warning")
                )
                is_success_cls = any(
                    c in cls for c in ("alert-success", "toast-success", "has-success")
                ) or any(
                    ic.is_displayed() for ic in elem.find_elements(By.CSS_SELECTOR, ".swal2-success")
                )
                boxes.append((is_danger, is_success_cls, txt))
            except StaleElementReferenceException:
                continue
        return boxes

    @classmethod
    def _classify_message(
        cls, text: str, is_danger: bool = False, is_success_cls: bool = False
    ) -> tuple[bool, str] | None:
        low = text.lower()
        for word in cls.ERROR_WORDS:
            if word in low:
                return False, text
        if re.search(r"\bsuccess", low):
            return True, text
        if is_danger:
            return False, text
        if is_success_cls:
            return True, text
        for word in cls.SUCCESS_WORDS:
            if word in low:
                return True, text
        return None

    def dismiss_result_swal(self) -> None:
        """Close non-confirmation SweetAlert result modals so subsequent interactions aren't blocked."""
        for modal in self.driver.find_elements(By.CSS_SELECTOR, ".swal2-modal, .swal2-popup"):
            try:
                if not modal.is_displayed() or self._is_swal_prompt(modal):
                    continue
                ok_btns = [
                    b for b in modal.find_elements(By.CSS_SELECTOR, ".swal2-confirm") if b.is_displayed()
                ]
                if not ok_btns:
                    continue
                self.click(ok_btns[0])
                WebDriverWait(
                    self.driver,
                    4,
                    ignored_exceptions=(NoSuchElementException, StaleElementReferenceException),
                ).until(
                    lambda d: not any(
                        m.is_displayed() and not self._is_swal_prompt(m)
                        for m in d.find_elements(By.CSS_SELECTOR, ".swal2-modal, .swal2-popup")
                    )
                )
                self.wait_for_page_load()
                self.wait_for_ajax_idle(timeout=5)
            except (TimeoutException, StaleElementReferenceException, NoSuchElementException):
                pass

    def _install_notify_hook(self) -> None:
        """Wrap `window.notify` once per page so transient toast messages are never missed."""
        try:
            self.driver.execute_script("""
                sessionStorage.removeItem('__last_notify_msg');
                sessionStorage.removeItem('__last_notify_type');
                if (typeof window.notify === 'function' && !window.__notify_wrapped_wf) {
                    var orig = window.__notify_orig || window.notify;
                    window.__notify_orig = orig;
                    window.notify = function(title, message, from, type) {
                        var full = [title, message].filter(Boolean).join(' ').trim();
                        if (full) {
                            sessionStorage.setItem('__last_notify_msg', full);
                            sessionStorage.setItem('__last_notify_type', String(type || '').toLowerCase());
                        }
                        return orig.apply(this, arguments);
                    };
                    window.__notify_wrapped_wf = true;
                }
            """)
        except Exception:
            pass

    def _read_notify_hook(self, driver: WebDriver | None = None) -> tuple[bool, str] | None:
        drv = driver or self.driver
        try:
            pair = drv.execute_script(
                "return [sessionStorage.getItem('__last_notify_msg') || '', "
                "sessionStorage.getItem('__last_notify_type') || ''];"
            )
            saved = str(pair[0] or "") if pair else ""
            saved_type = str(pair[1] or "").lower() if pair else ""
        except Exception:
            return None
        if not saved:
            return None
        return self._classify_message(
            saved,
            is_danger=saved_type in ("danger", "error", "warning"),
            is_success_cls=saved_type == "success",
        )

    def _clear_notify_hook(self) -> None:
        try:
            self.driver.execute_script(
                "sessionStorage.removeItem('__last_notify_msg'); sessionStorage.removeItem('__last_notify_type');"
            )
        except Exception:
            pass

    @staticmethod
    def _clean_message_text(message: str) -> str:
        cleaned = re.sub(r"<[^>]+>", " ", message or "")
        return re.sub(r"^[×x]?\s*close\s*", "", " ".join(cleaned.split()), flags=re.I)

    def _poll_visible_or_hooked_message(
        self,
        driver: WebDriver,
        boxes_before: set[str],
    ) -> tuple[bool, str] | None:
        for is_danger, is_success_cls, txt in self._visible_message_boxes(driver):
            if txt in boxes_before:
                continue
            classified = self._classify_message(
                txt, is_danger=is_danger, is_success_cls=is_success_cls
            )
            if classified is not None:
                return classified
        return self._read_notify_hook(driver)

    def message_after(self, action, timeout: int = 20) -> tuple[bool, str]:
        """Run `action()` and wait for a confirmation/error toast, alert, or SweetAlert message."""
        try:
            WebDriverWait(self.driver, 1.5, poll_frequency=0.2).until(
                lambda _d: not self.visible_elements(By.CSS_SELECTOR, self.TRANSIENT_TOAST_SELECTOR)
            )
        except TimeoutException:
            pass

        self._install_notify_hook()
        boxes_before = {txt for _, _, txt in self._visible_message_boxes()}
        action()

        ok, message = WebDriverWait(
            self.driver,
            timeout,
            poll_frequency=0.25,
            ignored_exceptions=(NoSuchElementException, StaleElementReferenceException),
        ).until(lambda d: self._poll_visible_or_hooked_message(d, boxes_before))

        self._clear_notify_hook()
        self.dismiss_result_swal()
        return ok, self._clean_message_text(message)

    def confirm(self, label: str = "yes", timeout: int = 15) -> bool:
        """Click the confirmation button inside a SweetAlert2 or Bootstrap modal."""
        return self.confirm_any((label,), timeout=timeout)

    def confirm_any(
        self,
        labels: tuple[str, ...] = ("yes", "ok", "confirm", "submit", "delete"),
        timeout: float = 2.5,
    ) -> bool:
        """Wait once (up to `timeout`) for any matching confirmation button inside a modal or SweetAlert2."""
        wanted = tuple(lbl.strip().lower() for lbl in labels if lbl and lbl.strip())

        def _find_enabled(d: WebDriver):
            has_swal_error = any(
                e.is_displayed() for e in d.find_elements(By.CSS_SELECTOR, ".swal2-error")
            )
            for btn in d.find_elements(
                By.CSS_SELECTOR,
                ".swal2-confirm, .swal2-modal button, .modal.in button, .modal.show button",
            ):
                try:
                    if not (btn.is_displayed() and btn.is_enabled()):
                        continue
                    cls = (btn.get_attribute("class") or "").lower()
                    if "disabled" in cls or "swal2-cancel" in cls:
                        continue
                    btn_text = (btn.text or "").lower()
                    if any(w in btn_text for w in wanted) or (
                        "swal2-confirm" in cls and not has_swal_error
                    ):
                        return btn
                except StaleElementReferenceException:
                    continue
            return None

        try:
            btn = WebDriverWait(
                self.driver,
                timeout,
                poll_frequency=0.2,
                ignored_exceptions=(NoSuchElementException, StaleElementReferenceException),
            ).until(_find_enabled)
            btn_text_before = (btn.text or "").strip().lower()
            had_swal_cancel = any(
                el.is_displayed()
                for el in self.driver.find_elements(By.CSS_SELECTOR, ".swal2-cancel")
            )
            self.click(btn)

            def _prompt_dismissed(d: WebDriver) -> bool:
                try:
                    if not btn.is_displayed():
                        return True
                    if (btn.text or "").strip().lower() != btn_text_before:
                        return True
                    if had_swal_cancel:
                        # SweetAlert2 removes 'show-swal2' and adds 'hide-swal2' immediately on click
                        modals = d.find_elements(By.CSS_SELECTOR, ".swal2-modal")
                        if modals and all(
                            "hide-swal2" in (m.get_attribute("class") or "")
                            or "show-swal2" not in (m.get_attribute("class") or "")
                            for m in modals
                        ):
                            return True
                        if not any(
                            el.is_displayed()
                            for el in d.find_elements(By.CSS_SELECTOR, ".swal2-cancel")
                        ):
                            return True
                    return False
                except (StaleElementReferenceException, NoSuchElementException):
                    return True

            try:
                WebDriverWait(self.driver, 1.0, poll_frequency=0.1).until(_prompt_dismissed)
            except TimeoutException:
                # Fallback when Chrome silently swallows the native click on an animating/unfocused modal
                try:
                    if btn.is_displayed() and not _prompt_dismissed(self.driver):
                        self.driver.execute_script("arguments[0].click();", btn)
                except (StaleElementReferenceException, NoSuchElementException):
                    pass
            return True
        except TimeoutException:
            return False

    def accept_browser_alert(self, timeout: int = 3) -> str:
        try:
            alert = WebDriverWait(self.driver, timeout).until(EC.alert_is_present())
            text = alert.text or ""
            alert.accept()
            return text.strip()
        except (TimeoutException, NoAlertPresentException):
            return ""

    # ------------------------------------------------------------------
    # Forms, Select2, Bootstrap-Select & File Upload
    # ------------------------------------------------------------------

    def find_field(self, label_text: str, root: WebElement | None = None) -> WebElement | None:
        wanted = self.normalize(label_text)
        scope = root if root is not None else self.driver

        for elem in scope.find_elements(*self.FIELD_CANDIDATES_LOCATOR):
            try:
                if not elem.is_displayed() or not elem.is_enabled():
                    continue
                attrs = (
                    elem.get_attribute("placeholder"),
                    elem.get_attribute("name"),
                    elem.get_attribute("id"),
                    elem.get_attribute("aria-label"),
                    elem.get_attribute("title"),
                )
                descriptor = self.normalize(" ".join(v or "" for v in attrs))
                if descriptor == wanted or (wanted and wanted in descriptor):
                    return elem
            except StaleElementReferenceException:
                continue

        label_prefix = "." if root is not None else ""
        labels = [lb for lb in scope.find_elements(By.XPATH, f"{label_prefix}//label") if lb.is_displayed()]
        for matcher in (lambda t: t == wanted, lambda t: t.startswith(wanted), lambda t: wanted in t):
            for lb in labels:
                if matcher(self.normalize(lb.text)):
                    lb_for = lb.get_attribute("for")
                    if lb_for:
                        matches = self.driver.find_elements(By.ID, lb_for)
                        if matches:
                            return matches[0]
                    try:
                        return lb.find_element(By.XPATH, self.FOLLOWING_FIELD_XPATH)
                    except NoSuchElementException:
                        continue
        return None

    def fill_field(self, label_text: str, value: str, root: WebElement | None = None) -> None:
        field = WebDriverWait(self.driver, 10).until(
            lambda _d: self.find_field(label_text, root=root)
        )
        self.safe_send_keys(field, value, clear=True)

    def pick_bootstrap_select(self, data_id: str, option_text: str, timeout: int = 10) -> str:
        toggle = WebDriverWait(self.driver, timeout).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, f"button[data-id='{data_id}']"))
        )
        self.click(toggle)
        opt_xpath = (
            f"//button[@data-id='{data_id}']/following-sibling::div"
            f"//span[@class='text'][contains(translate(normalize-space(.), "
            f"'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), {self.xpath_text(option_text.lower())})]"
        )
        option = WebDriverWait(self.driver, timeout).until(
            EC.element_to_be_clickable((By.XPATH, opt_xpath))
        )
        chosen = option.text.strip()
        self.click(option)
        return chosen

    def pick_select2(self, container_css: str, search_text: str, timeout: int = 10) -> str:
        box = WebDriverWait(self.driver, timeout).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, container_css))
        )
        self.click(box)
        search_inputs = self.visible_elements(
            By.CSS_SELECTOR, ".select2-container--open input.select2-search__field"
        )
        if search_inputs:
            search_inputs[0].clear()
            search_inputs[0].send_keys(search_text)
        self.wait_for_ajax_idle(timeout=5)

        def _find_opt(d: WebDriver):
            skip = ("please enter", "searching", "no result", "loading")
            opts = [
                o for o in d.find_elements(By.CSS_SELECTOR, ".select2-results__option")
                if o.is_displayed() and o.text.strip() and not any(w in o.text.lower() for w in skip)
            ]
            for opt in opts:
                if search_text.casefold() in opt.text.casefold():
                    return opt
            return opts[0] if opts and not search_text else None

        target = WebDriverWait(self.driver, timeout).until(_find_opt)
        chosen = target.text.strip()
        self.click(target)
        return chosen

    def select_option(self, label_text: str, option_text: str, root: WebElement | None = None) -> str:
        field = WebDriverWait(self.driver, 10).until(
            lambda _d: self.find_field(label_text, root=root)
        )
        if field.tag_name.lower() == "select" and field.is_displayed():
            select = Select(field)
            for opt in select.options:
                if opt.get_attribute("value") and option_text.casefold() in opt.text.casefold():
                    select.select_by_visible_text(opt.text)
                    return opt.text.strip()
            raise LookupError(f"No option matching '{option_text}' in '{label_text}'.")

        toggle = field.find_element(
            By.XPATH,
            "following::*[contains(@class, 'dropdown-toggle') or contains(@class, 'select2-selection')][1]",
        )
        self.click(toggle)
        search_inputs = self.visible_elements(
            By.CSS_SELECTOR, ".select2-container--open input.select2-search__field, .bs-searchbox input"
        )
        if search_inputs:
            search_inputs[0].clear()
            search_inputs[0].send_keys(option_text)
            self.wait_for_ajax_idle(timeout=5)

        menu_css = ".dropdown-menu.open li:not(.disabled) a, .dropdown-menu.show li:not(.disabled) a, .select2-results__option"
        options = WebDriverWait(self.driver, 6).until(
            lambda _d: [o for o in self.visible_elements(By.CSS_SELECTOR, menu_css) if o.text.strip()]
        )
        matched = [o for o in options if option_text.casefold() in o.text.casefold()]
        if not matched:
            raise LookupError(f"No option matching '{option_text}' in '{label_text}'.")
        chosen = matched[0].text.strip()
        self.click(matched[0])
        return chosen

    def attach_file(self, file_path: str | Path, root: WebElement | None = None) -> None:
        resolved = str(Path(file_path).resolve())
        if root is not None:
            inputs = root.find_elements(*self.FILE_INPUT_LOCATOR)
        else:
            inputs = self.driver.find_elements(By.XPATH, f"{self.MODAL_XPATH}//input[@type='file']")
            if not inputs:
                inputs = self.driver.find_elements(*self.FILE_INPUT_LOCATOR)
        if not inputs:
            raise SetupError("No file upload input found on the page.")
        file_input = inputs[-1]
        self.driver.execute_script(
            "arguments[0].style.display='block'; arguments[0].style.visibility='visible';",
            file_input,
        )
        file_input.send_keys(resolved)

    # ------------------------------------------------------------------
    # Tabs & Downloads
    # ------------------------------------------------------------------

    def switch_to_new_tab(self, old_handles: list[str], timeout: int = 10) -> bool:
        try:
            WebDriverWait(self.driver, timeout).until(
                lambda d: len(d.window_handles) > len(old_handles)
            )
        except TimeoutException:
            return False
        new_handles = [h for h in self.driver.window_handles if h not in old_handles]
        target = new_handles[-1] if new_handles else self.driver.window_handles[-1]
        self.driver.switch_to.window(target)
        self.wait_for_page_load()
        return True

    def close_extra_tabs(self, main_handle: str) -> None:
        for handle in list(self.driver.window_handles):
            if handle != main_handle:
                self.driver.switch_to.window(handle)
                self.driver.close()
        self.driver.switch_to.window(main_handle)

    def wait_for_download(
        self,
        download_dir: Path,
        before: set[str],
        ext: str = "",
        timeout: int = 30,
    ) -> Path | None:
        """Wait for a new non-empty downloaded file in `download_dir`."""
        expected_ext = ext.lower()

        def _ready(_d: WebDriver) -> Path | bool:
            candidates = []
            for name in os.listdir(download_dir):
                if name.endswith((".crdownload", ".tmp", ".part")):
                    continue
                if expected_ext and not name.lower().endswith(expected_ext):
                    continue
                if name in before:
                    continue
                path = download_dir / name
                if path.is_file() and path.stat().st_size > 0:
                    candidates.append(path)
            if not candidates:
                return False
            latest = max(candidates, key=lambda p: p.stat().st_mtime)
            size1 = latest.stat().st_size
            time.sleep(0.2)
            if latest.is_file() and latest.stat().st_size == size1 and size1 > 0:
                return latest
            return False

        try:
            result = WebDriverWait(self.driver, timeout, poll_frequency=0.5).until(_ready)
            return result if isinstance(result, Path) else None
        except TimeoutException:
            return None
