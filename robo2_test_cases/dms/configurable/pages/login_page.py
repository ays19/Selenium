"""Page Object for Robo2mation Login, Account Lockout, Status Errors, and Microsoft SSO."""
from __future__ import annotations

import time

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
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

    def open_login(self, base_url: str) -> None:
        base = base_url.rstrip("/")
        if self.active_username:
            self.clear_session()
            self.safe_get(f"{base}/login/")
            self.wait_for_page_load(timeout=12)
            return
        self.active_username = ""
        if self._has_username_box():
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
        self.open_login(base_url)
        self.submit_credentials(username, password)
        try:
            self.fast_wait(15).until(EC.invisibility_of_element_located(self.USERNAME_INPUT))
            self.active_username = username
        except TimeoutException as exc:
            self.active_username = ""
            raise AssertionError(
                f"Login as '{username}' failed (still on login page: {self.driver.current_url}). "
                f"Page message: {self.read_error_text()[:250]}"
            ) from exc

    def _visible_error_text(self) -> str:
        return (
            self.driver.execute_script(
                "var parts = [];"
                "document.querySelectorAll(arguments[0]).forEach(function(el) {"
                "  if (!el.getClientRects().length) return;"
                "  var st = window.getComputedStyle(el);"
                "  if (st.visibility === 'hidden' || st.display === 'none') return;"
                "  var txt = (el.textContent || '').replace(/\\s+/g, ' ').trim();"
                "  if (txt) parts.push(txt);"
                "});"
                "return parts.join(' | ');",
                self.ERROR_CONTAINER_SELECTOR,
            )
            or ""
        )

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
        expected_list = (
            [expected_substring]
            if isinstance(expected_substring, str)
            else list(expected_substring)
        )
        self.open_login(base_url)
        self.submit_credentials(username, password)

        last_error = [""]

        def _matched(_driver):
            combined = self._visible_error_text()
            if combined:
                if len(combined) >= len(last_error[0]):
                    last_error[0] = combined
                if any(exp.casefold() in combined.casefold() for exp in expected_list):
                    return combined
            return False

        try:
            return str(self.fast_wait(10).until(_matched))
        except TimeoutException:
            error_text = last_error[0] or self.read_error_text()
            if any(exp.casefold() in error_text.casefold() for exp in expected_list):
                return error_text
            expected_desc = (
                f"'{expected_list[0]}'"
                if len(expected_list) == 1
                else " or ".join(f"'{exp}'" for exp in expected_list)
            )
            raise AssertionError(
                f"Expected login error containing {expected_desc}, "
                f"but got: '{error_text[:300]}' (URL: {self.driver.current_url})"
            )

    def trigger_lockout(self, base_url: str, username: str, attempts: int = 5) -> str:
        """Submit wrong passwords up to ``attempts`` times on /login/, exiting early once locked."""
        self.open_login(base_url)
        last_msg = ""
        for i in range(1, attempts + 1):
            if not self._has_username_box():
                self.open_login(base_url)
            self.submit_credentials(username, f"WrongPass!{i}99")
            try:
                last_msg = str(
                    self.fast_wait(6).until(lambda _d: self._visible_error_text() or False)
                )
            except TimeoutException:
                last_msg = self.read_error_text()
            if "locked due to unsuccessful login attempts" in last_msg.casefold():
                return last_msg
        return last_msg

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
            current_url = self.driver.current_url.casefold()
            if "dashboard" in current_url:
                return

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

                    # If password is provided in .env and Microsoft offers password switch before FIDO/MFA, click it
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
            f"Microsoft SSO login did not redirect to dashboard within {timeout}s "
            f"(current URL: {self.driver.current_url})."
        )
