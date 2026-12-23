"""Page Object handling Robo2mation authentication and fast multi-user session switching."""
from __future__ import annotations

from contextlib import nullcontext

from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from .base_page import BasePage, SetupError


class LoginError(SetupError):
    """Raised when signing in to Robo2mation fails."""


class LoginPage(BasePage):
    """Encapsulates login, logout, and cookie-cached multi-user switching for Workflow tests."""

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
        self._cookie_cache: dict[str, list[dict]] = {}

    def _step(self, title: str):
        if self.reporter and self.reporter.test_uuid:
            return self.reporter.step(title)
        return nullcontext()

    def is_login_page_displayed(self, timeout: int = 5) -> bool:
        try:
            self.fast_wait(timeout).until(
                EC.visibility_of_element_located(self.USERNAME_INPUT)
            )
            return True
        except TimeoutException:
            return False

    def clear_session(self) -> None:
        try:
            self.driver.execute_script(
                "window.localStorage.clear(); window.sessionStorage.clear();"
            )
        except Exception:
            pass
        # Delete cookies while still on the application origin first (delete_all_cookies only affects current origin)
        try:
            self.driver.delete_all_cookies()
        except Exception:
            pass
        # Abort any in-flight AJAX requests from the previous user's page so a late
        # `Set-Cookie: sessionid=...` response cannot overwrite the next user's session.
        try:
            self.driver.get("about:blank")
        except Exception:
            pass
        try:
            self.driver.execute_cdp_cmd("Network.clearBrowserCookies", {})
        except Exception:
            pass

    def _save_cookies(self, username: str) -> None:
        key = username.strip().casefold()
        if not key:
            return
        try:
            cookies = self.driver.get_cookies()
            if cookies:
                # Keep one cookie per (name, path), preferring host-only over leading-dot domain cookies
                dedup: dict[tuple[str, str], dict] = {}
                for ck in cookies:
                    ck_key = (str(ck.get("name", "")), str(ck.get("path", "/")))
                    existing = dedup.get(ck_key)
                    if existing is None or (
                        str(existing.get("domain", "")).startswith(".")
                        and not str(ck.get("domain", "")).startswith(".")
                    ):
                        dedup[ck_key] = ck
                self._cookie_cache[key] = list(dedup.values())
        except Exception:
            pass

    def _try_restore_session(self, username: str, verify_route: str = "/workflow/case/inbox/") -> bool:
        """Restore cached cookies for `username` and confirm the session is still valid on the server."""
        key = username.strip().casefold()
        cached = self._cookie_cache.get(key)
        if not cached or not self.base_url:
            return False

        # Abort in-flight requests from the previous user's page and wipe all cookies cleanly
        self.clear_session()
        added = 0
        used_cdp = True
        for cookie in cached:
            cdp_payload = {
                "name": str(cookie.get("name", "")),
                "value": str(cookie.get("value", "")),
                "url": f"{self.base_url}/",
                "path": str(cookie.get("path") or "/"),
            }
            if cookie.get("secure") is not None:
                cdp_payload["secure"] = bool(cookie["secure"])
            if cookie.get("httpOnly") is not None:
                cdp_payload["httpOnly"] = bool(cookie["httpOnly"])
            if cookie.get("expiry") is not None:
                cdp_payload["expires"] = float(cookie["expiry"])
            if cookie.get("sameSite") in ("Strict", "Lax", "None"):
                cdp_payload["sameSite"] = cookie["sameSite"]
            # Only pass `domain` for leading-dot domain cookies; omit for host-only cookies
            if str(cookie.get("domain") or "").startswith("."):
                cdp_payload["domain"] = str(cookie["domain"])
            try:
                res = self.driver.execute_cdp_cmd("Network.setCookie", cdp_payload)
                if res and res.get("success"):
                    added += 1
                    continue
            except Exception:
                used_cdp = False
                break

        if not used_cdp:
            added = 0
            self.driver.get(f"{self.base_url}{self.LOGIN_ROUTE}")
            self.wait_for_page_load()
            for cookie in cached:
                payload = {
                    k: v for k, v in cookie.items()
                    if k in ("name", "value", "path", "domain", "secure", "httpOnly", "expiry", "sameSite")
                    and v is not None
                }
                if not str(payload.get("domain") or "").startswith("."):
                    payload.pop("domain", None)
                if payload.get("sameSite") not in ("Strict", "Lax", "None"):
                    payload.pop("sameSite", None)
                try:
                    self.driver.add_cookie(payload)
                    added += 1
                except WebDriverException:
                    payload.pop("domain", None)
                    try:
                        self.driver.add_cookie(payload)
                        added += 1
                    except WebDriverException:
                        continue

        if added == 0:
            self._cookie_cache.pop(key, None)
            return False

        path = verify_route if verify_route.startswith("/") else f"/{verify_route}"
        self.open_url(f"{self.base_url}{path}")
        cur_low = (self.driver.current_url or "").lower()
        body_low = self.body_text().casefold()
        has_error_page = any(
            w in body_low
            for w in (*self.GATEWAY_ERROR_WORDS, *self.SERVER_ERROR_WORDS, *self.ACCESS_DENIED_WORDS)
        )
        if "/login" in cur_low or self.visible_elements(*self.USERNAME_INPUT) or has_error_page:
            self._cookie_cache.pop(key, None)
            return False

        self._save_cookies(username)
        return True

    def login_as(self, username: str, password: str) -> None:
        if not self.base_url:
            raise LoginError("BASE_URL is not configured in dms/.env.")

        with self._step(f"Sign in as user '{username}'"):
            login_url = f"{self.base_url}{self.LOGIN_ROUTE}"
            for attempt in range(2):
                if (
                    attempt > 0
                    or "/login" not in (self.driver.current_url or "").lower()
                    or not self.visible_elements(*self.USERNAME_INPUT)
                ):
                    self.open_url(login_url)
                    if not self.visible_elements(*self.USERNAME_INPUT) and not self.is_login_page_displayed(timeout=2):
                        self.clear_session()
                        self.open_url(login_url)

                try:
                    self.fast_wait(5).until(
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
                    break
                except TimeoutException as exc:
                    popup = self.popup_text()
                    if not popup and attempt == 0:
                        # Retry once on transient blank login submit (e.g., stale CSRF token)
                        self.clear_session()
                        continue
                    raise LoginError(
                        f"Login as '{username}' failed. Check dms/.env. "
                        f"Page message: {popup or 'no error banner shown'}"
                    ) from exc

            self._save_cookies(username)

    def logout(self) -> None:
        with self._step("Log out of current session"):
            self.driver.get(f"{self.base_url}{self.LOGOUT_ROUTE}")
            self.wait_for_page_load()
            self.clear_session()
            self.driver.get(f"{self.base_url}{self.LOGIN_ROUTE}")
            self.wait_for_page_load()

    def switch_user(
        self,
        username: str,
        password: str,
        previous_username: str = "",
    ) -> None:
        with self._step(f"Switch session to user '{username}'"):
            if previous_username:
                cur_url = (self.driver.current_url or "").lower()
                if "/login" not in cur_url and not self.visible_elements(*self.USERNAME_INPUT):
                    self._save_cookies(previous_username)
            if self._try_restore_session(username):
                return
            # Clear local browser cookies WITHOUT hitting /login/logout/ so cached sessions remain valid
            self.clear_session()
            self.login_as(username, password)
