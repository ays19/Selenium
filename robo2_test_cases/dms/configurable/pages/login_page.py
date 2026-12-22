"""Page Object for Robo2mation Login, Account Lockout, Status Errors, and Microsoft SSO."""
from __future__ import annotations

import time
from urllib.parse import urlparse

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC

from report.pages.base_page import BasePage


class LoginPage(BasePage):
    USERNAME_INPUT = (
        By.XPATH,
        "//input[contains(@placeholder, 'Username') or @name='username' or @id='username']",
    )
    PASSWORD_INPUT = (
        By.XPATH,
        "//input[contains(@placeholder, 'Password') or @name='password' or @id='password']",
    )
    ERROR_CONTAINER_SELECTOR = (
        ".alert-danger, .alert-warning, .alert, [data-growl='container'], .growl-animated, "
        ".errorlist, .toast-error, .sweet-alert, .swal2-popup, .help-block, .text-danger, .login-error"
    )
    MICROSOFT_LOGIN_BTN = (
        By.XPATH,
        "//a[contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'microsoft')] "
        "| //button[contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'microsoft')]",
    )

    def __init__(self, driver, wait):
        super().__init__(driver, wait)
        self.active_username: str = ""

    def _has_username_box(self) -> bool:
        return bool(self.visible_elements(*self.USERNAME_INPUT))

    def clear_session(self) -> None:
        self.active_username = ""
        try:
            self.driver.delete_all_cookies()
        except Exception:
            pass
        try:
            self.driver.execute_script(
                "window.localStorage.clear(); window.sessionStorage.clear();"
            )
        except Exception:
            pass

    def dismiss_login_alerts(self) -> None:
        """Remove or close any stale growl/alert banners on /login/ before a fresh login attempt."""
        try:
            self.driver.execute_script(
                "document.querySelectorAll(arguments[0]).forEach(function(el) {"
                "  var btn = el.querySelector('.close, [data-growl=\"dismiss\"], [data-dismiss=\"alert\"]');"
                "  if (btn) { try { btn.click(); } catch(e) {} }"
                "  if (el.matches(\"[data-growl='container'], .growl-animated, .toast-error\")) {"
                "    el.remove();"
                "  }"
                "});",
                self.ERROR_CONTAINER_SELECTOR,
            )
        except WebDriverException:
            pass

    def open_login(self, base_url: str, *, fresh: bool = False) -> None:
        """Navigate to /login/. When ``fresh=True``, always clear session & reload to eliminate stale growl toasts."""
        base = base_url.rstrip("/")
        if fresh or self.active_username:
            self.clear_session()
            self.safe_get(f"{base}/login/")
            self.wait_for_page_load(timeout=12)
            self.dismiss_login_alerts()
            return
        self.active_username = ""
        if self._has_username_box():
            self.dismiss_login_alerts()
            return
        self.safe_get(base)
        self.wait_for_page_load(timeout=12)
        if not self._has_username_box():
            try:
                self.fast_wait(1.2).until(lambda _d: self._has_username_box())
            except TimeoutException:
                self.clear_session()
                self.safe_get(f"{base}/login/")
                self.wait_for_page_load(timeout=12)
        self.dismiss_login_alerts()

    def logout_if_needed(self, base_url: str) -> None:
        self.active_username = ""
        base = base_url.rstrip("/")
        self.safe_get(f"{base}/login/logout/")
        self.wait_for_page_load(timeout=10)
        if not self._has_username_box():
            try:
                self.fast_wait(1.2).until(lambda _d: self._has_username_box())
            except TimeoutException:
                self.clear_session()

    def submit_credentials(self, username: str, password: str) -> None:
        user_el = self.fast_wait(12).until(EC.visibility_of_element_located(self.USERNAME_INPUT))
        user_el.clear()
        user_el.send_keys(username)

        pass_el = self.fast_wait(12).until(EC.visibility_of_element_located(self.PASSWORD_INPUT))
        pass_el.clear()
        pass_el.send_keys(password, Keys.ENTER)
        self.wait_for_page_load(timeout=12)

    def login_expect_success(self, base_url: str, username: str, password: str) -> None:
        for attempt in range(2):
            self.open_login(base_url, fresh=(attempt > 0))
            self.submit_credentials(username, password)
            try:
                self.fast_wait(15).until(EC.invisibility_of_element_located(self.USERNAME_INPUT))
                self.active_username = username
                return
            except TimeoutException as exc:
                self.active_username = ""
                err_txt = self._visible_error_text()
                if not err_txt and attempt == 0:
                    continue
                raise AssertionError(
                    f"Login as '{username}' failed (still on login page: {self.driver.current_url}). "
                    f"Page message: {(err_txt or self.body_text())[:250]}"
                ) from exc

    def _visible_error_messages(self) -> list[str]:
        raw = self.driver.execute_script(
            "var parts = [];"
            "document.querySelectorAll(arguments[0]).forEach(function(el) {"
            "  if (!el.getClientRects().length) return;"
            "  var st = window.getComputedStyle(el);"
            "  if (st.visibility === 'hidden' || st.display === 'none') return;"
            "  var txt = (el.textContent || '').replace(/\\s+/g, ' ').trim();"
            "  if (txt && parts.indexOf(txt) === -1) parts.push(txt);"
            "});"
            "return parts;",
            self.ERROR_CONTAINER_SELECTOR,
        )
        return [str(p) for p in (raw or []) if p]

    def _visible_error_text(self) -> str:
        return " | ".join(self._visible_error_messages())

    def read_error_text(self) -> str:
        err = self._visible_error_text()
        return err if err else self.body_text()

    def login_expect_error(
        self,
        base_url: str,
        username: str,
        password: str,
        expected_substring: str | tuple[str, ...] | list[str],
    ) -> str:
        """Load a clean /login/ page, submit credentials, verify login is denied, and assert fresh error text."""
        expected_list = (
            [expected_substring]
            if isinstance(expected_substring, str)
            else list(expected_substring)
        )
        self.open_login(base_url, fresh=True)
        self.submit_credentials(username, password)

        last_error = [""]

        def _matched(_driver):
            msgs = self._visible_error_messages()
            if msgs:
                combined = " | ".join(msgs)
                if len(combined) >= len(last_error[0]):
                    last_error[0] = combined
                for msg in msgs:
                    if any(exp.casefold() in msg.casefold() for exp in expected_list):
                        return msg
                if any(exp.casefold() in combined.casefold() for exp in expected_list):
                    return combined
            return False

        try:
            matched_msg = str(self.fast_wait(10).until(_matched))
        except TimeoutException:
            if not self._has_username_box():
                raise AssertionError(
                    f"Expected login for '{username}' to be restricted, but user logged in "
                    f"(URL: {self.driver.current_url})."
                )
            error_text = last_error[0] or self.read_error_text()
            if any(exp.casefold() in error_text.casefold() for exp in expected_list):
                matched_msg = error_text
            else:
                expected_desc = (
                    f"'{expected_list[0]}'"
                    if len(expected_list) == 1
                    else " or ".join(f"'{exp}'" for exp in expected_list)
                )
                raise AssertionError(
                    f"Expected login error containing {expected_desc}, "
                    f"but got: '{error_text[:300]}' (URL: {self.driver.current_url})"
                )

        if not self._has_username_box():
            raise AssertionError(
                f"Login error appeared ('{matched_msg[:120]}'), but session left the login page "
                f"(URL: {self.driver.current_url})."
            )
        return matched_msg

    def trigger_lockout(self, base_url: str, username: str, attempts: int = 5) -> list[str]:
        """
        Submit exactly ``attempts`` wrong-password attempts on fresh /login/ reloads so stale
        growl toasts can never bleed across attempts. Returns the list of per-attempt messages.
        """
        messages: list[str] = []
        for i in range(1, attempts + 1):
            self.open_login(base_url, fresh=True)
            self.submit_credentials(username, f"WrongPass!{i}99")
            try:
                msg = str(
                    self.fast_wait(8).until(lambda _d: self._visible_error_text() or False)
                )
            except TimeoutException:
                msg = self.read_error_text()
            if not self._has_username_box():
                raise AssertionError(
                    f"Wrong-password attempt #{i} unexpectedly logged in for '{username}' "
                    f"(URL: {self.driver.current_url})."
                )
            messages.append(msg)
        return messages

    def _is_authenticated_dashboard(self, base_url: str) -> bool:
        current_url = self.driver.current_url
        cur_parsed = urlparse(current_url)
        base_parsed = urlparse(base_url)
        if base_parsed.netloc and cur_parsed.netloc.casefold() != base_parsed.netloc.casefold():
            return False
        if "dashboard" not in cur_parsed.path.casefold():
            return False
        if self._has_username_box():
            return False
        return bool(
            self.driver.execute_script(
                "return document.readyState !== 'loading' && "
                "!!(document.querySelector('#sidebar, .sidebar, nav, .navbar, .profile-menu, #header, .main-content, main'));"
            )
        )

    def login_with_microsoft(
        self,
        base_url: str,
        email: str = "",
        password: str = "",
        timeout: int = 90,
    ) -> None:
        self.active_username = ""
        base = base_url.rstrip("/")
        # Log out of Robo2mation only (preserve Microsoft SSO cookies in Chrome profile)
        self.safe_get(f"{base}/login/logout/")
        self.wait_for_page_load(timeout=10)
        if not self._has_username_box():
            self.safe_get(f"{base}/login/")
            self.wait_for_page_load(timeout=10)

        ms_btn = self.fast_wait(12).until(EC.element_to_be_clickable(self.MICROSOFT_LOGIN_BTN))
        self.click(ms_btn)

        email_submitted = False
        password_submitted = False
        kmsi_submitted = False
        tile_clicked = False
        fido_notified = False
        switched_to_password = False
        deadline = time.time() + timeout

        while time.time() < deadline:
            if self._is_authenticated_dashboard(base):
                return

            current_url = self.driver.current_url.casefold()
            if "login.microsoft.com" in current_url and "fido" in current_url:
                if not fido_notified:
                    print(
                        "   [MS SSO] Microsoft requested Windows Hello / Passkey verification — "
                        "complete the security prompt in the browser window (session will be cached in .chrome_ms_sso_profile)."
                    )
                    fido_notified = True
                time.sleep(0.4)
                continue

            if "login.microsoftonline.com" in current_url or "login.microsoft.com" in current_url:
                try:
                    if email and not tile_clicked:
                        tiles = self.visible_elements(
                            By.CSS_SELECTOR,
                            f"[data-test-id='{email}'], .tile-container .table[role='button'], .tile .table[role='button']",
                        )
                        matched_tile = next(
                            (
                                t for t in tiles
                                if email.casefold() in (t.text or t.get_attribute("data-test-id") or "").casefold()
                            ),
                            None,
                        )
                        if matched_tile is not None:
                            self.click(matched_tile)
                            tile_clicked = True
                            time.sleep(0.3)
                            continue

                    email_inputs = self.visible_elements(By.NAME, "loginfmt")
                    if email and email_inputs and not email_submitted:
                        self.set_value(email_inputs[0], email)
                        next_btns = self.visible_elements(By.ID, "idSIButton9")
                        if next_btns:
                            self.click(next_btns[0])
                            email_submitted = True
                            time.sleep(0.3)
                            continue

                    if password and not password_submitted and not switched_to_password:
                        pwd_switch = self.visible_elements(
                            By.CSS_SELECTOR,
                            "#idA_PWD_SwitchToPassword, #signInAnotherWay, a[id*='SwitchToPassword']",
                        )
                        if pwd_switch and not self.visible_elements(By.NAME, "passwd"):
                            self.click(pwd_switch[0])
                            switched_to_password = True
                            time.sleep(0.3)
                            continue

                    pwd_inputs = self.visible_elements(By.NAME, "passwd")
                    if password and pwd_inputs and not password_submitted:
                        self.set_value(pwd_inputs[0], password)
                        sign_btns = self.visible_elements(By.ID, "idSIButton9")
                        if sign_btns:
                            self.click(sign_btns[0])
                            password_submitted = True
                            time.sleep(0.3)
                            continue

                    if not email_inputs and not pwd_inputs and not kmsi_submitted:
                        body_low = self.body_text().casefold()
                        kmsi_box = self.visible_elements(By.ID, "KmsiCheckboxField")
                        yes_btns = self.visible_elements(By.ID, "idSIButton9")
                        if yes_btns and (kmsi_box or "stay signed in" in body_low):
                            self.click(yes_btns[0])
                            kmsi_submitted = True
                            time.sleep(0.3)
                            continue
                except (
                    NoSuchElementException,
                    StaleElementReferenceException,
                    ElementClickInterceptedException,
                    ElementNotInteractableException,
                ):
                    pass

            time.sleep(0.25)

        raise AssertionError(
            f"Microsoft SSO login did not redirect to authenticated dashboard at '{base}' within {timeout}s "
            f"(current URL: {self.driver.current_url})."
        )
