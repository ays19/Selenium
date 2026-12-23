"""Page Object for Workflow system notifications & email verification (WF-TC185-193, WF-TC204-205)."""
from __future__ import annotations

import base64
import email
from email.header import decode_header
from email.utils import parsedate_to_datetime
import imaplib
import json
import os
import re
import subprocess
import threading
import time
from typing import Sequence

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from .base_page import BasePage


class NotificationPage(BasePage):
    """Encapsulates top-bar system notification bell and notification list checks."""

    PRIMARY_BELL_LOCATOR = (By.ID, "notification_bell")
    FALLBACK_BELL_SELECTORS = (
        "a[href*='notification' i]",
        "#notificationDropdown",
        ".notification-bell",
        "li.dropdown a i.fa-bell",
        "a[title*='Notification' i]",
        "[aria-label*='Notification' i]",
    )
    NOTIFICATION_BAR_LOCATOR = (By.ID, "notification_bar")
    PRIMARY_ITEMS_LOCATOR = (By.CSS_SELECTOR, "#notification_bar a[data-id]")
    FALLBACK_ITEM_SELECTORS = (
        "#notification_bar .list-group a",
        ".notification-list li",
        ".notification-item",
        "#notification_list li",
        "#notification_list a",
        ".dropdown-menu.show li",
        ".dropdown-menu.open li",
    )

    def _find_bell(self):
        primary = self.visible_elements(*self.PRIMARY_BELL_LOCATOR)
        if primary:
            return primary[0]
        for css in self.FALLBACK_BELL_SELECTORS:
            elems = self.visible_elements(By.CSS_SELECTOR, css)
            if elems:
                return elems[0]
        return None

    def open_notifications(self) -> None:
        if self.visible_elements(*self.NOTIFICATION_BAR_LOCATOR):
            return
        bell = self._find_bell()
        if bell is None:
            raise LookupError("Could not locate system notification bell icon in navbar.")

        self.click(bell)
        try:
            WebDriverWait(self.driver, 2, poll_frequency=0.2).until(
                lambda _d: bool(self.visible_elements(*self.NOTIFICATION_BAR_LOCATOR))
            )
        except TimeoutException:
            self.driver.execute_script(
                "if (window.jQuery) { window.jQuery(arguments[0]).trigger('click'); } "
                "else { arguments[0].click(); }",
                bell,
            )
            try:
                WebDriverWait(self.driver, 3, poll_frequency=0.2).until(
                    lambda _d: bool(self.visible_elements(*self.NOTIFICATION_BAR_LOCATOR))
                )
            except TimeoutException:
                pass
        try:
            WebDriverWait(self.driver, 3, poll_frequency=0.2).until(
                lambda _d: bool(self.visible_elements(*self.PRIMARY_ITEMS_LOCATOR))
            )
        except TimeoutException:
            pass

    def snapshot_notification_ids(self) -> set[str]:
        """Return currently present notification data-id values in 1 atomic JS call."""
        ids = self.driver.execute_script(
            "var out = [];"
            "document.querySelectorAll(arguments[0]).forEach(function(el) {"
            "  var id = (el.getAttribute('data-id') || '').trim();"
            "  if (id) out.push(id);"
            "}); return out;",
            self.PRIMARY_ITEMS_LOCATOR[1],
        )
        return set(ids or [])

    def get_notification_texts(
        self,
        limit: int = 20,
        ignore_ids: set[str] | None = None,
    ) -> list[str]:
        """Open notification bell and extract up to `limit` visible notification texts in 1 JS call."""
        self.open_notifications()
        selector_chain = [self.PRIMARY_ITEMS_LOCATOR[1], *self.FALLBACK_ITEM_SELECTORS]
        raw = self.driver.execute_script(
            """
            var selectors = arguments[0], ignored = arguments[1], limit = arguments[2];
            for (var s = 0; s < selectors.length; s++) {
                var nodes = document.querySelectorAll(selectors[s]);
                var out = [];
                for (var i = 0; i < nodes.length && out.length < limit; i++) {
                    var el = nodes[i];
                    if (!el.getClientRects().length) continue;
                    var st = window.getComputedStyle(el);
                    if (!st || st.display === 'none' || st.visibility === 'hidden') continue;
                    var nid = (el.getAttribute('data-id') || '').trim();
                    if (nid && ignored[nid]) continue;
                    var txt = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
                    if (txt) out.push(txt);
                }
                if (out.length) return out;
            }
            return [];
            """,
            selector_chain,
            {str(x): True for x in (ignore_ids or ())},
            int(limit),
        )
        return list(raw or [])

    def wait_for_notification(
        self,
        keywords: Sequence[str],
        timeout: int = 25,
        refresh_interval: int = 4,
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
            return WebDriverWait(self.driver, max(timeout, 5), poll_frequency=0.8).until(_check)
        except TimeoutException as exc:
            if time.monotonic() >= deadline:
                raise AssertionError(
                    f"System notification matching {list(keywords)} did not appear within {timeout}s."
                ) from exc
            raise

    @staticmethod
    def _matches_keywords(
        entry: str,
        required: Sequence[str],
        any_of: Sequence[str] = (),
    ) -> bool:
        low = entry.casefold()
        if not all(kw in low for kw in required):
            return False
        if any_of and not any(kw in low for kw in any_of):
            return False
        return True

    def find_in_notification_history(
        self,
        required_keywords: Sequence[str],
        any_keywords: Sequence[str] = (),
        max_pages: int = 5,
        ignore_ids: set[str] | None = None,
    ) -> str | None:
        """Scan paginated /api/v1/announcement/get-notification-page-wise/ history for older notifications."""
        req = [k.strip().casefold() for k in required_keywords if k and k.strip()]
        any_of = [k.strip().casefold() for k in any_keywords if k and k.strip()]
        if not req:
            return None

        items = self.driver.execute_async_script(
            r"""
            var maxPages = arguments[0] || 5;
            var cb = arguments[arguments.length - 1];
            var pages = [];
            for (var p = 1; p <= maxPages; p++) pages.push(p);
            Promise.all(pages.map(function(pageNum) {
                return new Promise(function(resolve) {
                    if (!window.jQuery) { resolve([]); return; }
                    jQuery.getJSON('/api/v1/announcement/get-notification-page-wise/?page=' + pageNum, function(d) {
                        resolve((d && d.results) || []);
                    }).fail(function() { resolve([]); });
                });
            })).then(function(lists) {
                var merged = [].concat.apply([], lists);
                cb(merged.map(function(item) {
                    return {
                        id: String((item && item.id) || ''),
                        title: String((item && item.title) || '')
                    };
                }));
            }).catch(function() { cb([]); });
            """,
            int(max_pages),
        ) or []

        for item in items:
            nid = str(item.get("id") or "").strip()
            if ignore_ids and nid and nid in ignore_ids:
                continue
            title = re.sub(r"<[^>]+>", " ", str(item.get("title") or ""))
            title = " ".join(title.split())
            if title and self._matches_keywords(title, req, any_of):
                return title
        return None

    def find_matching_app_id_in_history(
        self,
        candidate_app_ids: Sequence[str],
        any_keywords: Sequence[str] = (),
        max_pages: int = 10,
    ) -> tuple[str, str] | None:
        """Scan up to `max_pages` of notification history and return the first `(app_id, title)` matching `any_keywords`."""
        candidates = [(aid.strip(), aid.strip().casefold()) for aid in candidate_app_ids if aid and aid.strip()]
        any_of = [k.strip().casefold() for k in any_keywords if k and k.strip()]
        if not candidates:
            return None

        items = self.driver.execute_async_script(
            r"""
            var maxPages = arguments[0] || 10;
            var cb = arguments[arguments.length - 1];
            var pages = [];
            for (var p = 1; p <= maxPages; p++) pages.push(p);
            Promise.all(pages.map(function(pageNum) {
                return new Promise(function(resolve) {
                    if (!window.jQuery) { resolve([]); return; }
                    jQuery.getJSON('/api/v1/announcement/get-notification-page-wise/?page=' + pageNum, function(d) {
                        resolve((d && d.results) || []);
                    }).fail(function() { resolve([]); });
                });
            })).then(function(lists) {
                var merged = [].concat.apply([], lists);
                cb(merged.map(function(item) { return String((item && item.title) || ''); }));
            }).catch(function() { cb([]); });
            """,
            int(max_pages),
        ) or []

        for raw_title in items:
            title = " ".join(re.sub(r"<[^>]+>", " ", str(raw_title or "")).split())
            if not title:
                continue
            low = title.casefold()
            if any_of and not any(kw in low for kw in any_of):
                continue
            for orig_id, low_id in candidates:
                if low_id in low:
                    return orig_id, title
        return None

    def wait_for_notification_with_markers(
        self,
        required_keywords: Sequence[str],
        any_keywords: Sequence[str] = (),
        timeout: int = 20,
        refresh_interval: int = 5,
        ignore_ids: set[str] | None = None,
        check_history_pages: int = 5,
    ) -> str:
        """Check both live bell and notification history for an item matching `required_keywords` + any `any_keywords`."""
        req = [k.strip().casefold() for k in required_keywords if k and k.strip()]
        any_of = [k.strip().casefold() for k in any_keywords if k and k.strip()]
        if not req:
            raise ValueError("At least one required keyword is needed to match a notification.")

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
                texts = []

            for entry in texts:
                if self._matches_keywords(entry, req, any_of):
                    return entry

            if check_history_pages > 0:
                hist = self.find_in_notification_history(
                    req,
                    any_keywords=any_of,
                    max_pages=check_history_pages,
                    ignore_ids=ignore_ids,
                )
                if hist:
                    return hist
            return None

        try:
            return WebDriverWait(self.driver, max(timeout, 3), poll_frequency=1.0).until(_check)
        except TimeoutException as exc:
            if time.monotonic() >= deadline:
                raise AssertionError(
                    f"System notification matching {list(required_keywords)} "
                    f"(with any of {list(any_keywords)}) did not appear within {timeout}s."
                ) from exc
            raise


class EmailNotificationChecker:
    """Email verification helper supporting single-process Windows Outlook COM polling and IMAP."""

    _OUTLOOK_POLL_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$account = __ACCOUNT_JSON__ | ConvertFrom-Json
$rawKeywords = __KEYWORDS_JSON__ | ConvertFrom-Json
$keywords = @($rawKeywords | ForEach-Object { [string]$_ })
$rawAnyKeywords = __ANY_KEYWORDS_JSON__ | ConvertFrom-Json
$anyKeywords = @($rawAnyKeywords | ForEach-Object { [string]$_ } | Where-Object { $_ })
$minEpoch = [double](__MIN_EPOCH_JSON__ | ConvertFrom-Json)
$timeoutSec = [double](__TIMEOUT_JSON__ | ConvertFrom-Json)
$pollSec = [double](__POLL_JSON__ | ConvertFrom-Json)
$recipient = [string](__RECIPIENT_JSON__ | ConvertFrom-Json)

$ol = New-Object -ComObject Outlook.Application
$ns = $ol.GetNamespace('MAPI')
try { $ns.Logon($null, $null, $false, $false) } catch {}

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

$sw = [System.Diagnostics.Stopwatch]::StartNew()
$lastSync = -15.0

while ($true) {
    if (($sw.Elapsed.TotalSeconds - $lastSync) -ge 10.0) {
        try { $ns.SendAndReceive($false) } catch {}
        $lastSync = $sw.Elapsed.TotalSeconds
    }

    foreach ($fid in @(6, 23)) {
        try {
            $folder = if ($store) { $store.GetDefaultFolder($fid) } else { $ns.GetDefaultFolder($fid) }
            if (-not $folder) { continue }
            $items = $folder.Items
            if (-not $items -or $items.Count -le 0) { continue }
            $items.Sort('[ReceivedTime]', $true)
            $maxScan = if ($minEpoch -gt 0) { 25 } else { 50 }
            $limit = [Math]::Min($maxScan, $items.Count)
            for ($i = 1; $i -le $limit; $i++) {
                try {
                    $it = $items.Item($i)
                    if (-not $it) { continue }
                    if ($minEpoch -gt 0) {
                        $recEpoch = [DateTimeOffset]::new($it.ReceivedTime.ToUniversalTime()).ToUnixTimeSeconds()
                        if ($recEpoch -lt ($minEpoch - 120)) { break }
                        if ($recEpoch -lt $minEpoch) { continue }
                    }
                    if ($recipient) {
                        $toCc = (([string]$it.To) + ' ' + ([string]$it.CC)).ToLowerInvariant()
                        if (-not $toCc.Contains($recipient.ToLowerInvariant())) { continue }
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
                    if ($matched -and $anyKeywords.Count -gt 0) {
                        $anyHit = $false
                        foreach ($akw in $anyKeywords) {
                            if ($hay.Contains(([string]$akw).ToLowerInvariant())) {
                                $anyHit = $true
                                break
                            }
                        }
                        if (-not $anyHit) { $matched = $false }
                    }
                    if ($matched) {
                        @{
                            found = $true
                            folder = [string]$folder.Name
                            account = $accountName
                            subject = $subj
                            to = [string]$it.To
                            received = ([string]$it.ReceivedTime)
                            elapsed_s = [Math]::Round($sw.Elapsed.TotalSeconds, 1)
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

    $remaining = $timeoutSec - $sw.Elapsed.TotalSeconds
    if ($remaining -le 0) { break }
    $sleepMs = [int]([Math]::Min($pollSec, $remaining) * 1000)
    if ($sleepMs -gt 0) { Start-Sleep -Milliseconds $sleepMs }
}

@{ found = $false; account = $accountName; elapsed_s = [Math]::Round($sw.Elapsed.TotalSeconds, 1) } | ConvertTo-Json -Compress
"""

    def __init__(self, settings: dict[str, object] | None):
        self.settings = settings
        self._active_procs: set[subprocess.Popen] = set()
        self._proc_lock = threading.Lock()

    def terminate_active_polls(self) -> None:
        """Terminate any in-flight Outlook PowerShell COM polling subprocesses cleanly."""
        with self._proc_lock:
            procs = list(self._active_procs)
            self._active_procs.clear()
        for proc in procs:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            except Exception:
                pass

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

    def _poll_outlook(
        self,
        wanted: list[str],
        timeout: int,
        poll_interval: float,
        min_received_epoch: float | None = None,
        expected_recipient: str = "",
        any_wanted: list[str] | None = None,
    ) -> tuple[bool, str]:
        """Poll Windows Outlook COM inside one PowerShell process for fast, low-overhead detection."""
        account = str((self.settings or {}).get("account") or "")

        def _ps_json(val: object) -> str:
            raw = json.dumps(val).replace("'", "''")
            return f"'{raw}'"

        script = (
            self._OUTLOOK_POLL_SCRIPT
            .replace("__ACCOUNT_JSON__", _ps_json(account))
            .replace("__KEYWORDS_JSON__", _ps_json(wanted))
            .replace("__ANY_KEYWORDS_JSON__", _ps_json(list(any_wanted or [])))
            .replace("__MIN_EPOCH_JSON__", _ps_json(float(min_received_epoch or 0)))
            .replace("__TIMEOUT_JSON__", _ps_json(float(timeout)))
            .replace("__POLL_JSON__", _ps_json(float(max(poll_interval, 1.0))))
            .replace("__RECIPIENT_JSON__", _ps_json(expected_recipient.strip()))
        )
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        startupinfo = None
        if os.name == "nt" and hasattr(subprocess, "STARTUPINFO"):
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 0  # SW_HIDE
        proc: subprocess.Popen | None = None
        try:
            proc = subprocess.Popen(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-WindowStyle",
                    "Hidden",
                    "-EncodedCommand",
                    encoded,
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=no_win,
                startupinfo=startupinfo,
            )
            with self._proc_lock:
                self._active_procs.add(proc)
            stdout, stderr = proc.communicate(timeout=max(int(timeout) + 25, 45))
        except subprocess.TimeoutExpired:
            if proc is not None:
                try:
                    proc.kill()
                    proc.communicate(timeout=2)
                except Exception:
                    pass
            return False, f"Outlook email check timed out waiting for {wanted} ({timeout}s)."
        except Exception as exc:
            return False, f"Outlook check failed: {exc}"
        finally:
            if proc is not None:
                with self._proc_lock:
                    self._active_procs.discard(proc)

        if proc.returncode != 0:
            err = self._clean_ps_error(stderr or stdout or "")
            return False, f"Outlook check failed: {err or f'PowerShell exited with code {proc.returncode}'}"

        output = (stdout or "").strip().splitlines()
        if not output:
            return False, f"No Outlook email matching {wanted} received within {timeout}s."
        try:
            res = json.loads(output[-1])
        except json.JSONDecodeError as exc:
            return False, f"Invalid Outlook check response: {exc}"

        if res.get("found"):
            folder = res.get("folder") or "Inbox"
            acct = res.get("account") or account or "Outlook"
            subject = res.get("subject") or ""
            return (
                True,
                f"Outlook email found in '{folder}' ({acct}) with subject '{subject}'.",
            )
        return False, f"No Outlook email matching {wanted} received within {timeout}s."

    def _poll_imap(
        self,
        wanted: list[str],
        keywords: Sequence[str],
        timeout: int,
        poll_interval: float,
        min_received_epoch: float | None = None,
        expected_recipient: str = "",
        any_wanted: list[str] | None = None,
    ) -> tuple[bool, str]:
        host = str(self.settings["host"])
        port = int(self.settings.get("port", 993))
        user = str(self.settings["user"])
        password = str(self.settings["password"]).replace(" ", "")
        folder = str(self.settings.get("folder", "INBOX"))

        folders_to_check = [folder]
        if host.lower() == "imap.gmail.com" and folder.upper() == "INBOX":
            folders_to_check.append('"[Gmail]/Spam"')

        deadline = time.monotonic() + timeout
        recipient_needle = expected_recipient.strip().casefold()
        client: imaplib.IMAP4_SSL | None = None

        try:
            while True:
                try:
                    if client is None:
                        client = imaplib.IMAP4_SSL(host, port)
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
                                    if dt is None or dt.timestamp() < min_received_epoch:
                                        continue
                                except Exception:
                                    continue
                            if recipient_needle:
                                to_cc = f"{parsed.get('To', '')} {parsed.get('Cc', '')}".casefold()
                                if recipient_needle not in to_cc:
                                    continue
                            subject = self._decode_header_value(parsed.get("Subject"))
                            body = self._extract_body(parsed)
                            haystack = f"{subject}\n{body}".casefold()
                            if all(kw in haystack for kw in wanted) and (
                                not any_wanted or any(akw in haystack for akw in any_wanted)
                            ):
                                return True, f"Email found in {target_folder} with subject '{subject}'."
                except Exception as exc:
                    if client is not None:
                        try:
                            client.logout()
                        except Exception:
                            pass
                        client = None
                    if time.monotonic() >= deadline:
                        return False, f"IMAP check failed: {exc}"

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False, f"No email matching {list(keywords)} received within {timeout}s."
                time.sleep(min(poll_interval, remaining))
        finally:
            if client is not None:
                try:
                    client.logout()
                except Exception:
                    pass

    def wait_for_email(
        self,
        keywords: Sequence[str],
        since_minutes: int = 15,
        timeout: int = 62,
        poll_interval: float = 2.0,
        min_received_epoch: float | None = None,
        expected_recipient: str = "",
        any_keywords: Sequence[str] = (),
    ) -> tuple[bool, str]:
        """Poll recent mailbox messages (Windows Outlook desktop or IMAP) for all `keywords` (and optional `any_keywords`)."""
        del since_minutes  # retained for call-site backward compatibility
        if not self.is_configured():
            return False, (
                "Email verification is not configured "
                "(set WORKFLOW_EMAIL_BACKEND=outlook or WORKFLOW_IMAP_* in .env)."
            )

        wanted = [k.strip().casefold() for k in keywords if k and k.strip()]
        any_wanted = [k.strip().casefold() for k in any_keywords if k and k.strip()]
        if not wanted:
            return False, "At least one keyword is required to match an email."

        backend = str(self.settings.get("backend") or "imap").lower()
        if backend == "outlook":
            return self._poll_outlook(
                wanted,
                timeout=timeout,
                poll_interval=poll_interval,
                min_received_epoch=min_received_epoch,
                expected_recipient=expected_recipient,
                any_wanted=any_wanted,
            )
        return self._poll_imap(
            wanted,
            keywords=keywords,
            timeout=timeout,
            poll_interval=poll_interval,
            min_received_epoch=min_received_epoch,
            expected_recipient=expected_recipient,
            any_wanted=any_wanted,
        )
