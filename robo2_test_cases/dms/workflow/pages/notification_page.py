"""Page Object for Workflow system notifications & optional IMAP email verification (WF-TC185-193, WF-TC204-205)."""
from __future__ import annotations

from datetime import datetime, timedelta
import email
from email.header import decode_header
import imaplib
import time
from typing import Sequence

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from .base_page import BasePage


class NotificationPage(BasePage):
    """Encapsulates top-bar system notification bell and notification list checks."""

    BELL_SELECTORS = (
        "a[href*='notification' i]",
        "#notification_bell",
        "#notificationDropdown",
        ".notification-bell",
        "li.dropdown a i.fa-bell",
        "a[title*='Notification' i]",
        "[aria-label*='Notification' i]",
    )
    NOTIFICATION_ITEM_SELECTORS = (
        ".notification-list li",
        ".notification-item",
        "#notification_list li",
        "#notification_list a",
        ".dropdown-menu.show li",
        ".dropdown-menu.open li",
        "ul.dropdown-menu li a",
    )

    def open_notifications(self) -> None:
        for css in self.BELL_SELECTORS:
            elems = self.visible_elements(By.CSS_SELECTOR, css)
            if elems:
                self.click(elems[0])
                self.wait_for_ajax_idle(timeout=5)
                return
        raise LookupError("Could not locate system notification bell icon in navbar.")

    def get_notification_texts(self, limit: int = 20) -> list[str]:
        self.open_notifications()
        items: list[str] = []
        for css in self.NOTIFICATION_ITEM_SELECTORS:
            for el in self.driver.find_elements(By.CSS_SELECTOR, css):
                try:
                    if el.is_displayed():
                        txt = " ".join(el.text.split())
                        if txt:
                            items.append(txt)
                except StaleElementReferenceException:
                    continue
            if items:
                break
        return items[:limit]

    def wait_for_notification(
        self,
        keywords: Sequence[str],
        timeout: int = 25,
        refresh_interval: int = 5,
    ) -> str:
        """Poll system notifications until an item matching all `keywords` appears."""
        wanted = [k.strip().casefold() for k in keywords if k and k.strip()]
        if not wanted:
            raise ValueError("At least one keyword is required to match a notification.")

        deadline = time.monotonic() + timeout
        last_refresh = 0.0

        def _check(_d) -> str | None:
            nonlocal last_refresh
            now_t = time.monotonic()
            if now_t - last_refresh >= refresh_interval:
                if last_refresh > 0:
                    self.driver.refresh()
                    self.wait_for_page_load()
                    self.wait_for_ajax_idle(timeout=5)
                last_refresh = now_t

            try:
                texts = self.get_notification_texts()
            except LookupError:
                return None

            for entry in texts:
                low = entry.casefold()
                if all(kw in low for kw in wanted):
                    return entry
            return None

        try:
            return WebDriverWait(self.driver, max(timeout, 5), poll_frequency=1.0).until(_check)
        except TimeoutException as exc:
            if time.monotonic() >= deadline:
                raise AssertionError(
                    f"System notification matching {list(keywords)} did not appear within {timeout}s."
                ) from exc
            raise


class EmailNotificationChecker:
    """Optional IMAP email verification helper for Workflow mail notification tests."""

    def __init__(self, settings: dict[str, object] | None):
        self.settings = settings

    def is_configured(self) -> bool:
        return bool(
            self.settings
            and self.settings.get("host")
            and self.settings.get("user")
            and self.settings.get("password")
        )

    @staticmethod
    def _decode_header_value(raw_value: str | None) -> str:
        if not raw_value:
            return ""
        parts = []
        for chunk, encoding in decode_header(raw_value):
            if isinstance(chunk, bytes):
                parts.append(chunk.decode(encoding or "utf-8", errors="replace"))
            else:
                parts.append(str(chunk))
        return "".join(parts)

    @staticmethod
    def _extract_body(msg: email.message.Message) -> str:
        chunks: list[str] = []
        if msg.is_multipart():
            for part in msg.walk():
                ctype = part.get_content_type()
                if ctype in ("text/plain", "text/html"):
                    payload = part.get_payload(decode=True)
                    if payload:
                        charset = part.get_content_charset() or "utf-8"
                        chunks.append(payload.decode(charset, errors="replace"))
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                charset = msg.get_content_charset() or "utf-8"
                chunks.append(payload.decode(charset, errors="replace"))
        return "\n".join(chunks)

    def wait_for_email(
        self,
        keywords: Sequence[str],
        since_minutes: int = 15,
        timeout: int = 30,
    ) -> tuple[bool, str]:
        """Search recent IMAP mailbox messages for all `keywords`."""
        if not self.is_configured():
            return False, "IMAP email verification is not configured (set WORKFLOW_IMAP_* in .env)."

        host = str(self.settings["host"])
        port = int(self.settings.get("port", 993))
        user = str(self.settings["user"])
        password = str(self.settings["password"])
        folder = str(self.settings.get("folder", "INBOX"))
        wanted = [k.strip().casefold() for k in keywords if k and k.strip()]

        since_date = (datetime.now() - timedelta(days=1 if since_minutes > 720 else 0)).strftime("%d-%b-%Y")
        deadline = time.monotonic() + timeout

        while True:
            try:
                with imaplib.IMAP4_SSL(host, port) as client:
                    client.login(user, password)
                    client.select(folder, readonly=True)
                    status, data = client.search(None, "SINCE", since_date)
                    if status == "OK" and data and data[0]:
                        msg_ids = data[0].split()[-25:]
                        for msg_id in reversed(msg_ids):
                            res, msg_data = client.fetch(msg_id, "(RFC822)")
                            if res != "OK" or not msg_data:
                                continue
                            raw_bytes = next(
                                (item[1] for item in msg_data if isinstance(item, tuple) and len(item) > 1),
                                None,
                            )
                            if not raw_bytes:
                                continue
                            parsed = email.message_from_bytes(raw_bytes)
                            subject = self._decode_header_value(parsed.get("Subject"))
                            body = self._extract_body(parsed)
                            haystack = f"{subject}\n{body}".casefold()
                            if all(kw in haystack for kw in wanted):
                                return True, f"Email found with subject '{subject}'."
            except Exception as exc:
                if time.monotonic() >= deadline:
                    return False, f"IMAP check failed: {exc}"

            if time.monotonic() >= deadline:
                return False, f"No email matching {list(keywords)} received within {timeout}s."
            time.sleep(3)
