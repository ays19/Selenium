"""Page Object for Workflow system notifications & email verification (WF-TC185-193, WF-TC204-205)."""
from __future__ import annotations

import base64
import email
from email.header import decode_header
from email.utils import parsedate_to_datetime
import imaplib
import json
import re
import subprocess
import time
from typing import Sequence

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from .base_page import BasePage


class NotificationPage(BasePage):
    """Encapsulates top-bar system notification bell and notification list checks."""

    BELL_SELECTORS = (
        "#notification_bell",
        "a[href*='notification' i]",
        "#notificationDropdown",
        ".notification-bell",
        "li.dropdown a i.fa-bell",
        "a[title*='Notification' i]",
        "[aria-label*='Notification' i]",
    )
    NOTIFICATION_BAR_LOCATOR = (By.ID, "notification_bar")
    NOTIFICATION_ITEM_SELECTORS = (
        "#notification_bar a[data-id]",
        "#notification_bar .list-group a",
        ".notification-list li",
        ".notification-item",
        "#notification_list li",
        "#notification_list a",
        ".dropdown-menu.show li",
        ".dropdown-menu.open li",
        "ul.dropdown-menu li a",
    )

    def open_notifications(self) -> None:
        if self.visible_elements(*self.NOTIFICATION_BAR_LOCATOR):
            return
        for css in self.BELL_SELECTORS:
            elems = self.visible_elements(By.CSS_SELECTOR, css)
            if not elems:
                continue
            bell = elems[0]
            self.click(bell)
            try:
                WebDriverWait(self.driver, 2).until(
                    lambda _d: bool(self.visible_elements(*self.NOTIFICATION_BAR_LOCATOR))
                )
            except TimeoutException:
                self.driver.execute_script(
                    "if (window.jQuery) { window.jQuery(arguments[0]).trigger('click'); } "
                    "else { arguments[0].click(); }",
                    bell,
                )
                try:
                    WebDriverWait(self.driver, 3).until(
                        lambda _d: bool(self.visible_elements(*self.NOTIFICATION_BAR_LOCATOR))
                    )
                except TimeoutException:
                    pass
            try:
                WebDriverWait(self.driver, 4).until(
                    lambda _d: bool(
                        self.visible_elements(By.CSS_SELECTOR, "#notification_bar a[data-id]")
                    )
                )
            except TimeoutException:
                pass
            return
        raise LookupError("Could not locate system notification bell icon in navbar.")

    def snapshot_notification_ids(self) -> set[str]:
        """Return currently present notification data-id values so subsequent checks only match new alerts."""
        ids: set[str] = set()
        for el in self.driver.find_elements(By.CSS_SELECTOR, "#notification_bar a[data-id]"):
            try:
                nid = (el.get_attribute("data-id") or "").strip()
                if nid:
                    ids.add(nid)
            except StaleElementReferenceException:
                continue
        return ids

    def get_notification_texts(
        self,
        limit: int = 20,
        ignore_ids: set[str] | None = None,
    ) -> list[str]:
        self.open_notifications()
        items: list[str] = []
        for css in self.NOTIFICATION_ITEM_SELECTORS:
            for el in self.driver.find_elements(By.CSS_SELECTOR, css):
                try:
                    if not el.is_displayed():
                        continue
                    nid = (el.get_attribute("data-id") or "").strip()
                    if ignore_ids and nid and nid in ignore_ids:
                        continue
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
        ignore_ids: set[str] | None = None,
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
                last_refresh = now_t

            try:
                texts = self.get_notification_texts(ignore_ids=ignore_ids)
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
    """Email verification helper supporting local Windows Outlook desktop and IMAP."""

    _OUTLOOK_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$account = __ACCOUNT_JSON__ | ConvertFrom-Json
$rawKeywords = __KEYWORDS_JSON__ | ConvertFrom-Json
$keywords = @($rawKeywords | ForEach-Object { [string]$_ })
$minEpoch = [double](__MIN_EPOCH_JSON__ | ConvertFrom-Json)
$ol = New-Object -ComObject Outlook.Application
$ns = $ol.GetNamespace('MAPI')
try { $ns.Logon($null, $null, $false, $false) } catch {}
try { $ns.SendAndReceive($false) } catch {}
$store = $null
if ($account) {
    $store = $ns.Stores | Where-Object { $_.DisplayName -ieq $account } | Select-Object -First 1
}
if (-not $store) {
    try { $store = $ns.DefaultStore } catch {}
}
if (-not $store) {
    try { $store = $ns.GetDefaultFolder(6).Store } catch {}
}
$accountName = if ($store) { [string]$store.DisplayName } else { [string]$account }
for ($attempt = 0; $attempt -lt 2; $attempt++) {
    if ($attempt -gt 0) {
        Start-Sleep -Seconds 6
    }
    foreach ($fid in @(6, 23)) {
        try {
            $folder = if ($store) { $store.GetDefaultFolder($fid) } else { $ns.GetDefaultFolder($fid) }
            if (-not $folder) { continue }
            $items = $folder.Items
            if (-not $items -or $items.Count -le 0) { continue }
            $items.Sort('[ReceivedTime]', $true)
            $limit = [Math]::Min(25, $items.Count)
            for ($i = 1; $i -le $limit; $i++) {
                try {
                    $it = $items.Item($i)
                    if (-not $it) { continue }
                    if ($minEpoch -gt 0) {
                        $recEpoch = [DateTimeOffset]::new($it.ReceivedTime.ToUniversalTime()).ToUnixTimeSeconds()
                        if ($recEpoch -lt $minEpoch) { continue }
                    }
                    $subj = [string]$it.Subject
                    $body = [string]$it.Body
                    $hay = ($subj + "`n" + $body).ToLowerInvariant()
                    $matched = $true
                    foreach ($kw in $keywords) {
                        if (-not $hay.Contains(([string]$kw).ToLowerInvariant())) {
                            $matched = $false
                            break
                        }
                    }
                    if ($matched) {
                        @{
                            found = $true
                            folder = [string]$folder.Name
                            account = $accountName
                            subject = $subj
                            received = ([string]$it.ReceivedTime)
                        } | ConvertTo-Json -Compress
                        exit 0
                    }
                } catch {
                    continue
                }
            }
        } catch {
            continue
        }
    }
}
@{ found = $false; account = $accountName } | ConvertTo-Json -Compress
"""

    def __init__(self, settings: dict[str, object] | None):
        self.settings = settings

    def is_configured(self) -> bool:
        if not self.settings:
            return False
        backend = str(self.settings.get("backend") or "imap").lower()
        if backend == "outlook":
            return True
        return bool(
            self.settings.get("host")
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

    @staticmethod
    def _clean_ps_error(raw: str) -> str:
        text = (raw or "").replace("#< CLIXML", "")
        text = text.replace("_x000D__x000A_", " ")
        text = re.sub(r"<[^>]+>", " ", text)
        return " ".join(text.split())[:300]

    def _check_outlook_once(
        self,
        wanted: list[str],
        min_received_epoch: float | None = None,
    ) -> dict[str, object]:
        account = str((self.settings or {}).get("account") or "")
        def _ps_json(val: object) -> str:
            raw = json.dumps(val).replace("'", "''")
            return f"'{raw}'"

        script = (
            self._OUTLOOK_SCRIPT
            .replace("__ACCOUNT_JSON__", _ps_json(account))
            .replace("__KEYWORDS_JSON__", _ps_json(wanted))
            .replace("__MIN_EPOCH_JSON__", _ps_json(float(min_received_epoch or 0)))
        )
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=35,
        )
        if proc.returncode != 0:
            err = self._clean_ps_error(proc.stderr or proc.stdout or "")
            raise RuntimeError(err or f"PowerShell exited with code {proc.returncode}")
        output = (proc.stdout or "").strip().splitlines()
        if not output:
            return {"found": False}
        return json.loads(output[-1])

    def _poll_outlook(
        self,
        wanted: list[str],
        timeout: int,
        poll_interval: int,
        min_received_epoch: float | None = None,
    ) -> tuple[bool, str]:
        deadline = time.monotonic() + timeout
        while True:
            try:
                res = self._check_outlook_once(wanted, min_received_epoch=min_received_epoch)
                if res.get("found"):
                    folder = res.get("folder") or "Inbox"
                    account = res.get("account") or "Outlook"
                    subject = res.get("subject") or ""
                    return (
                        True,
                        f"Outlook email found in '{folder}' ({account}) with subject '{subject}'.",
                    )
            except Exception as exc:
                if time.monotonic() >= deadline:
                    return False, f"Outlook check failed: {exc}"

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False, f"No Outlook email matching {wanted} received within {timeout}s."
            time.sleep(min(poll_interval, remaining))

    def wait_for_email(
        self,
        keywords: Sequence[str],
        since_minutes: int = 15,
        timeout: int = 62,
        poll_interval: int = 5,
        min_received_epoch: float | None = None,
    ) -> tuple[bool, str]:
        """Poll recent mailbox messages (Windows Outlook desktop or IMAP) for all `keywords`."""
        if not self.is_configured():
            return False, "Email verification is not configured (set WORKFLOW_EMAIL_BACKEND=outlook or WORKFLOW_IMAP_* in .env)."

        wanted = [k.strip().casefold() for k in keywords if k and k.strip()]
        if not wanted:
            return False, "At least one keyword is required to match an email."

        backend = str(self.settings.get("backend") or "imap").lower()
        if backend == "outlook":
            return self._poll_outlook(
                wanted,
                timeout=timeout,
                poll_interval=poll_interval,
                min_received_epoch=min_received_epoch,
            )

        host = str(self.settings["host"])
        port = int(self.settings.get("port", 993))
        user = str(self.settings["user"])
        password = str(self.settings["password"]).replace(" ", "")
        folder = str(self.settings.get("folder", "INBOX"))

        folders_to_check = [folder]
        if host.lower() == "imap.gmail.com" and folder.upper() == "INBOX":
            folders_to_check.append('"[Gmail]/Spam"')

        deadline = time.monotonic() + timeout

        while True:
            try:
                with imaplib.IMAP4_SSL(host, port) as client:
                    client.login(user, password)
                    for target_folder in folders_to_check:
                        status, count_data = client.select(target_folder, readonly=True)
                        if status != "OK" or not count_data or not count_data[0]:
                            continue
                        try:
                            total = int(count_data[0])
                        except (TypeError, ValueError):
                            continue
                        if total <= 0:
                            continue

                        oldest = max(1, total - 24)
                        for seq_num in range(total, oldest - 1, -1):
                            res, msg_data = client.fetch(str(seq_num), "(RFC822)")
                            if res != "OK" or not msg_data:
                                continue
                            raw_bytes = next(
                                (item[1] for item in msg_data if isinstance(item, tuple) and len(item) > 1),
                                None,
                            )
                            if not raw_bytes:
                                continue
                            parsed = email.message_from_bytes(raw_bytes)
                            if min_received_epoch:
                                try:
                                    dt = parsedate_to_datetime(parsed.get("Date") or "")
                                    if dt is not None and dt.timestamp() < min_received_epoch:
                                        continue
                                except Exception:
                                    pass
                            subject = self._decode_header_value(parsed.get("Subject"))
                            body = self._extract_body(parsed)
                            haystack = f"{subject}\n{body}".casefold()
                            if all(kw in haystack for kw in wanted):
                                return True, f"Email found in {target_folder} with subject '{subject}'."
            except Exception as exc:
                if time.monotonic() >= deadline:
                    return False, f"IMAP check failed: {exc}"

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False, f"No email matching {list(keywords)} received within {timeout}s."
            time.sleep(min(poll_interval, remaining))
