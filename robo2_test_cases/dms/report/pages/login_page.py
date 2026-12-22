"""Page Object handling Robo2mation login, logout, and user session switching."""
from __future__ import annotations

from contextlib import nullcontext

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from .base_page import BasePage


class LoginError(RuntimeError):
    """Raised when signing in to Robo2mation fails."""


class LoginPage(BasePage):
    """Encapsulates authentication actions using Selenium Page Object Model."""

    USERNAME_INPUT = (By.XPATH, "//input[contains(@placeholder, 'Username')]")
    PASSWORD_INPUT = (By.XPATH, "//input[contains(@placeholder, 'Password')]")
    MESSAGE_SELECTORS = (
        ".toast, .alert, .swal2-popup, [role='alert'], .snackbar, "
        ".Toastify__toast, .ant-message, .growl-animated, [data-notify]"
    )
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

    def _has_username_box(self) -> bool:
        return bool(self.visible_elements(*self.USERNAME_INPUT))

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

    def get_popup_message(self) -> str:
        messages = [
            el.text.strip()
            for el in self.visible_elements(By.CSS_SELECTOR, self.MESSAGE_SELECTORS)
            if (el.text or "").strip()
        ]
        return " | ".join(messages)

    def _ensure_on_login_form(self) -> None:
        """Reach the login form without burning 5s when an older session is active."""
        if not self._has_username_box():
            self.safe_get(self.base_url)
            self.wait_for_page_load(timeout=12)

        if not self._has_username_box():
            # Either redirected into an authenticated dashboard or slow render — check quickly
            try:
                self.fast_wait(1.5).until(lambda _d: self._has_username_box())
            except TimeoutException:
                self.clear_session()
                self.safe_get(self.base_url)
                self.wait_for_page_load(timeout=12)

    def login_as(self, username: str, password: str) -> None:
        if not self.base_url:
            raise LoginError("BASE_URL is not configured in .env.")

        with self._step(f"Sign in as user '{username}'"):
            for attempt in range(2):
                self._ensure_on_login_form()

                user_field = self.fast_wait(12).until(
                    EC.visibility_of_element_located(self.USERNAME_INPUT)
                )
                user_field.clear()
                user_field.send_keys(username)

                pass_field = self.driver.find_element(*self.PASSWORD_INPUT)
                pass_field.clear()
                pass_field.send_keys(password, Keys.ENTER)

                try:
                    self.fast_wait(15).until(
                        EC.invisibility_of_element_located(self.USERNAME_INPUT)
                    )
                    return
                except TimeoutException as exc:
                    popup = self.get_popup_message()
                    if not popup and attempt == 0:
                        self.clear_session()
                        self.safe_get(self.base_url)
                        self.wait_for_page_load(timeout=12)
                        continue
                    raise LoginError(
                        f"Login as '{username}' failed. Check .env credentials. "
                        f"Page message: {popup or 'no error banner shown'}"
                    ) from exc

    def logout(self) -> None:
        with self._step("Log out of current session"):
            self.safe_get(f"{self.base_url}{self.LOGOUT_ROUTE}")
            self.wait_for_page_load(timeout=10)
            if not self._has_username_box():
                self.clear_session()
                self.safe_get(self.base_url)
                self.wait_for_page_load(timeout=10)

    def switch_user(self, username: str, password: str) -> None:
        with self._step(f"Switch session to user '{username}'"):
            self.logout()
            self.login_as(username, password)
