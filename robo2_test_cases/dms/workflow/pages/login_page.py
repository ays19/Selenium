"""Page Object handling Robo2mation authentication and multi-user session switching."""
from __future__ import annotations

from contextlib import nullcontext

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from .base_page import BasePage, SetupError


class LoginError(SetupError):
    """Raised when signing in to Robo2mation fails."""


class LoginPage(BasePage):
    """Encapsulates login, logout, and user switching for Workflow tests."""

    USERNAME_INPUT = (By.XPATH, "//input[contains(@placeholder, 'Username')]")
    PASSWORD_INPUT = (By.XPATH, "//input[contains(@placeholder, 'Password')]")
    SUBMIT_BTN = (By.CSS_SELECTOR, "button.btn-login, button[type='submit']")
    PRELOADER = (By.CSS_SELECTOR, ".se-pre-con")
    LOGIN_ROUTE = "/login/"
    LOGOUT_ROUTE = "/login/logout/"

    def __init__(
        self,
        driver: WebDriver,
        wait: WebDriverWait,
        base_url: str,
        reporter=None,
    ):
        super().__init__(driver, wait)
        self.base_url = (base_url or "").rstrip("/")
        self.reporter = reporter

    def _step(self, title: str):
        if self.reporter and self.reporter.test_uuid:
            return self.reporter.step(title)
        return nullcontext()

    def is_login_page_displayed(self, timeout: int = 5) -> bool:
        try:
            WebDriverWait(self.driver, timeout).until(
                EC.visibility_of_element_located(self.USERNAME_INPUT)
            )
            return True
        except TimeoutException:
            return False

    def clear_session(self) -> None:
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

    def login_as(self, username: str, password: str) -> None:
        if not self.base_url:
            raise LoginError("BASE_URL is not configured in dms/.env.")

        with self._step(f"Sign in as user '{username}'"):
            login_url = f"{self.base_url}{self.LOGIN_ROUTE}"
            if "/login" not in (self.driver.current_url or "").lower() or not self.is_login_page_displayed(timeout=1):
                self.driver.get(login_url)
                self.wait_for_page_load()
                if not self.is_login_page_displayed(timeout=3):
                    self.clear_session()
                    self.driver.get(login_url)
                    self.wait_for_page_load()

            try:
                WebDriverWait(self.driver, 5).until(
                    EC.invisibility_of_element_located(self.PRELOADER)
                )
            except TimeoutException:
                pass

            user_field = self.wait.until(EC.visibility_of_element_located(self.USERNAME_INPUT))
            pass_field = self.wait.until(EC.visibility_of_element_located(self.PASSWORD_INPUT))
            for field, val in ((user_field, username), (pass_field, password)):
                field.clear()
                field.send_keys(val)
                if (field.get_attribute("value") or "") != val:
                    self.driver.execute_script(
                        "arguments[0].value = arguments[1];"
                        "arguments[0].dispatchEvent(new Event('input', {bubbles: true}));"
                        "arguments[0].dispatchEvent(new Event('change', {bubbles: true}));",
                        field,
                        val,
                    )

            submit_btn = self.wait.until(EC.presence_of_element_located(self.SUBMIT_BTN))
            self.driver.execute_script(
                "if (window.jQuery) { window.jQuery(arguments[0]).trigger('click'); } "
                "else { arguments[0].click(); }",
                submit_btn,
            )

            try:
                self.wait.until(EC.invisibility_of_element_located(self.USERNAME_INPUT))
                self.wait.until(lambda d: "/login" not in (d.current_url or "").lower())
                self.wait_for_page_load()
            except TimeoutException as exc:
                popup = self.popup_text() or "no error banner shown"
                raise LoginError(
                    f"Login as '{username}' failed. Check dms/.env. Page message: {popup}"
                ) from exc

    def logout(self) -> None:
        with self._step("Log out of current session"):
            self.driver.get(f"{self.base_url}{self.LOGOUT_ROUTE}")
            self.wait_for_page_load()
            self.clear_session()
            self.driver.get(f"{self.base_url}{self.LOGIN_ROUTE}")
            self.wait_for_page_load()

    def switch_user(self, username: str, password: str) -> None:
        with self._step(f"Switch session to user '{username}'"):
            self.logout()
            self.login_as(username, password)
