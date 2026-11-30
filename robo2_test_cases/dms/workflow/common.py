"""
Core POM + Data-Driven + Allure + Excel test harness for the Workflow test suite (WF-TC185 to WF-TC247).

Architecture (mirrors dms/common.py and dms/report/common.py):
- workflow_config.py -> Loads dms/.env (+ optional .env.workflow), routes, roles, & directories
- workflow_data.py   -> Process defaults, queue metadata, sample payloads, & unique tag helpers
- allure_reporter.py -> Allure 2 nested step logging, screenshots, & failure DOM/tracebacks (no pytest)
- pages/             -> Pure Selenium Page Object Model classes
- common.py          -> WorkflowSession facade, browser factory, Excel reporter, & run_workflow_test()
"""
from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import re
import sys
import time
import traceback
from typing import Callable, Sequence

# Ensure both `dms/workflow/` and `dms/` are importable without colliding with `dms/pages/`
WORKFLOW_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = WORKFLOW_DIR.parent
for _p in (str(PROJECT_ROOT), str(WORKFLOW_DIR)):
    if _p in sys.path:
        sys.path.remove(_p)
    sys.path.insert(0, _p)

from allure_commons.types import AttachmentType  # noqa: E402
import openpyxl  # noqa: E402
from selenium import webdriver  # noqa: E402
from selenium.common.exceptions import (  # noqa: E402
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.chrome.options import Options  # noqa: E402
from selenium.webdriver.remote.webdriver import WebDriver  # noqa: E402
from selenium.webdriver.support.ui import WebDriverWait  # noqa: E402

from workflow.allure_reporter import AllureReporter  # noqa: E402
from workflow.pages import (  # noqa: E402
    CaseFormPage,
    CaseListPage,
    CaseSummaryPage,
    DelegationPage,
    EmailNotificationChecker,
    GlobalSearchPage,
    LoginError,
    LoginPage,
    NotificationPage,
    ReassignPage,
    SetupError,
)
from workflow import workflow_config as cfg  # noqa: E402
from workflow import workflow_data as data  # noqa: E402
from workflow.workflow_config import (  # noqa: E402
    ALLURE_RESULTS_DIR,
    BASE_URL,
    DOWNLOAD_DIR as _DOWNLOAD_DIR_PATH,
    EVIDENCE_HEADER,
    EVIDENCE_LINK,
    EXCEL_PATH,
    HEADER_ROW,
    SAMPLE_DIR as _SAMPLE_DIR_PATH,
    SCREENSHOT_DIR as _SCREENSHOT_DIR_PATH,
    SHEET_NAME,
    TESTER_NAME,
    WorkflowConfigError,
    active_excel_and_sheet as _config_active_excel_and_sheet,
    get_profile,
    is_headless,
    require_env,
    route_url,
)

# Re-export convenient path constants as strings (matching dms/common.py & report/common.py)
SCREENSHOT_DIR: str = str(_SCREENSHOT_DIR_PATH)
DOWNLOAD_DIR: str = str(_DOWNLOAD_DIR_PATH)
SAMPLE_DIR: str = str(_SAMPLE_DIR_PATH)

_LAST_SAVED_SHOTS: dict[str, list[str]] = {}


class BlockedTest(RuntimeError):
    """Raised when required Workflow test data, processes, or accounts are missing."""


# =============================================================================
# 1. High-Level POM + Allure Session Facade
# =============================================================================

class WorkflowSession:
    """High-level facade combining Workflow Page Objects, multi-user switching, and Allure steps."""

    def __init__(self, driver: WebDriver, wait: WebDriverWait, reporter: AllureReporter):
        self.driver = driver
        self.wait = wait
        self.reporter = reporter
        self.login = LoginPage(driver, wait, BASE_URL, reporter)
        self.cases = CaseListPage(driver, wait)
        self.form = CaseFormPage(driver, wait)
        self.summary = CaseSummaryPage(driver, wait)
        self.delegation = DelegationPage(driver, wait)
        self.reassign = ReassignPage(driver, wait)
        self.notifications = NotificationPage(driver, wait)
        self.email_checker = EmailNotificationChecker(cfg.email_settings())
        self.global_search = GlobalSearchPage(driver, wait)

        self._logged_in = False
        self.current_role = ""
        self.current_username = ""
        self._cleanups: list[tuple[str, Callable[[], None]]] = []

    def step(self, title: str):
        return self.reporter.step(title)

    def register_cleanup(self, name: str, fn: Callable[[], None]) -> None:
        """Register a LIFO cleanup callback executed in `finally` before browser quit."""
        self._cleanups.append((name, fn))

    def run_cleanups(self) -> None:
        while self._cleanups:
            name, fn = self._cleanups.pop()
            try:
                fn()
            except Exception as exc:
                print(f"   [Warning] Cleanup '{name}' failed: {short(exc)}")

    def login_as_role(self, role_key: str) -> str:
        profile = get_profile(role_key)
        if self._logged_in:
            if (
                self.current_username.strip().casefold()
                == profile.username.strip().casefold()
            ):
                self.current_role = role_key
                return profile.username
            self.login.switch_user(profile.username, profile.password)
        else:
            self.login.login_as(profile.username, profile.password)
            self._logged_in = True
        self.current_role = role_key
        self.current_username = profile.username
        return profile.username

    def as_role(self, role_key: str, fn: Callable[[], object]):
        """Execute `fn()` as `role_key`, then restore the previous user session if one existed."""
        prev_role = self.current_role
        prev_user = self.current_username
        was_logged_in = self._logged_in

        self.login_as_role(role_key)
        try:
            return fn()
        finally:
            if was_logged_in and prev_role:
                if (
                    self.current_username.strip().casefold()
                    != prev_user.strip().casefold()
                ):
                    self.login_as_role(prev_role)

    # Queue Navigation Helpers

    def open_queue(self, route: str, label: str = "") -> None:
        title = label or route
        with self.step(f"Open Workflow queue ({title})"):
            self.cases.open_queue(BASE_URL, route)

    def open_inbox(self) -> None:
        self.open_queue(cfg.ROUTE_INBOX, "Inbox")

    def open_draft(self) -> None:
        self.open_queue(cfg.ROUTE_DRAFT, "Draft")

    def open_query(self) -> None:
        self.open_queue(cfg.ROUTE_QUERY, "Query")

    def open_at_risk(self) -> None:
        self.open_queue(cfg.ROUTE_AT_RISK, "At Risk")

    def open_overdue(self) -> None:
        self.open_queue(cfg.ROUTE_OVERDUE, "Overdue")

    def open_unclaimed(self) -> None:
        self.open_queue(cfg.ROUTE_UNCLAIMED, "Unclaimed")

    def open_participated(self) -> None:
        self.open_queue(cfg.ROUTE_PARTICIPATED, "My Participated")

    def open_new_case(self) -> None:
        with self.step("Open New Case initiation page"):
            self.form.open_new_case_page(BASE_URL, cfg.ROUTE_NEW_CASE)

    def open_self_delegation(self) -> None:
        with self.step("Open Manage Delegatee page"):
            self.delegation.open_self_delegation(BASE_URL, cfg.ROUTE_SELF_DELEGATION)

    def open_manage_delegation(self) -> None:
        with self.step("Open Admin Manage Delegation page"):
            self.delegation.open_manage_delegation(BASE_URL, cfg.ROUTE_MANAGE_DELEGATION)

    def setup_temporary_managed_delegation(
        self,
        delegator_username: str,
        delegatee_role: str | Sequence[str] = ("approver_2", "delegatee", "approver"),
        send_pending_task: bool = False,
    ) -> tuple[str, str]:
        """Ensure an active managed delegation exists from `delegator_username` to a delegatee role, registering cleanup."""
        self.login_as_role("approver")
        role_candidates = (
            [delegatee_role]
            if isinstance(delegatee_role, str)
            else list(delegatee_role)
        )
        delegatee = ""
        for rkey in role_candidates:
            try:
                uname = get_profile(rkey).username
            except WorkflowConfigError:
                continue
            if uname.strip().casefold() != self.current_username.strip().casefold():
                delegatee = uname
                break
        if not delegatee and role_candidates:
            delegatee = get_profile(role_candidates[0]).username

        self.open_manage_delegation()
        if self.delegation.find_active_managed_row(delegator_username, delegatee) is not None:
            return delegator_username, delegatee

        with self.step(
            f"Create managed delegation '{delegator_username}' -> '{delegatee}' "
            f"(send_pending_task={send_pending_task})"
        ):
            ok, msg = self.delegation.add_managed_delegation(
                delegator_username,
                delegatee,
                send_pending_task=send_pending_task,
            )
            if not ok:
                raise SetupError(
                    f"Failed to assign managed delegatee '{delegatee}' for '{delegator_username}': {msg}"
                )

        def _cleanup() -> None:
            self.login_as_role("approver")
            self.delegation.open_manage_delegation(BASE_URL, cfg.ROUTE_MANAGE_DELEGATION)
            revoked, revoke_msg = self.delegation.revoke_active_managed_delegation(
                delegator_username, delegatee
            )
            if not revoked:
                raise RuntimeError(revoke_msg)

        self.register_cleanup(
            f"revoke managed delegation {delegator_username} -> {delegatee}",
            _cleanup,
        )
        return delegator_username, delegatee

    def open_reassign(self) -> None:
        with self.step("Open User Reassign page"):
            self.reassign.open_reassign_page(BASE_URL, cfg.ROUTE_REASSIGN)

    def reassign_application_to_user(
        self,
        app_id: str,
        target_usernames: str | Sequence[str],
    ) -> str:
        """Reassign a pending application to a matching user via /workflow/manage_process/reassign."""
        targets = (
            [target_usernames]
            if isinstance(target_usernames, str)
            else list(target_usernames)
        )
        self.open_reassign()
        with self.step(f"Reassign application '{app_id}' to {targets}"):
            ok, msg = self.reassign.reassign_application(app_id, targets)
            if not ok:
                raise SetupError(
                    f"Failed to reassign application '{app_id}' to {targets}: {msg}"
                )
        return msg

    def setup_temporary_delegation(
        self,
        delegator_role: str = "approver",
        delegatee_role: str = "delegatee",
    ) -> tuple[str, str]:
        """Ensure an active self-delegation exists from `delegator_role` to `delegatee_role`, registering cleanup."""
        delegator = get_profile(delegator_role).username
        delegatee = get_profile(delegatee_role).username
        if delegator.strip().casefold() == delegatee.strip().casefold():
            raise BlockedTest(
                "Delegatee user must differ from delegator user. "
                "Set WORKFLOW_PROFILE_DELEGATEE_USERNAME and "
                "WORKFLOW_PROFILE_DELEGATEE_PASSWORD in dms/.env."
            )

        self.login_as_role(delegator_role)
        self.open_self_delegation()
        if self.delegation.find_active_row(delegatee) is not None:
            return delegator, delegatee
        if self.delegation.find_active_row("") is not None:
            raise SetupError(
                f"User '{delegator}' already has an active delegation to another user; "
                "revoke it before running delegation tests."
            )

        with self.step(f"Delegate '{delegator}' tasks to '{delegatee}'"):
            ok, msg = self.delegation.add_self_delegatee(delegatee)
            if not ok:
                raise SetupError(f"Failed to assign delegatee '{delegatee}': {msg}")

        def _cleanup() -> None:
            self.login_as_role(delegator_role)
            self.delegation.open_self_delegation(BASE_URL, cfg.ROUTE_SELF_DELEGATION)
            revoked, revoke_msg = self.delegation.revoke_active_self_delegation(delegatee)
            if not revoked:
                raise RuntimeError(revoke_msg)

        self.register_cleanup(f"revoke delegation {delegator} -> {delegatee}", _cleanup)
        return delegator, delegatee

    def initiate_application(
        self,
        process_key: str = "default",
        process_name: str = "",
        field_values: dict[str, str] | None = None,
        comment: str = "",
        assign_user: str | None = None,
        tag: str = "",
    ) -> dict[str, str]:
        """Start, fill, and submit a new Workflow application and return its metadata."""
        target_process = (process_name or data.get_process_name(process_key)).strip()
        if not target_process:
            raise BlockedTest(
                f"Workflow process for '{process_key}' is not configured. "
                "Set WORKFLOW_PROCESS_DEFAULT in dms/.env or DEFAULT_PROCESS_NAME in workflow_data.py."
            )

        self.open_new_case()
        with self.step(f"Start new application for process '{target_process}'"):
            self.form.start_process(target_process)
            app_id = self.form.extract_app_id()

        with self.step("Fill application eForm fields"):
            if field_values:
                self.form.fill_eform(field_values)
            self.form.fill_required_fields_defaults(tag=tag or data.unique_tag())

        with self.step("Submit application"):
            ok, message = self.form.submit_or_approve(comment=comment, assign_user=assign_user)
            if not ok:
                raise AssertionError(f"Application submission failed: {message}")
            app_id = app_id or self.form.parse_app_id_from_text(message) or self.form.extract_app_id()

        return {
            "process_name": target_process,
            "app_id": app_id,
            "message": message,
        }

    def verify_system_and_email_notification(
        self,
        keywords: Sequence[str],
        require_email: bool = False,
        timeout: int = 25,
        email_timeout: int | None = None,
        ignore_notification_ids: set[str] | None = None,
        min_email_epoch: float | None = None,
        email_keywords: Sequence[str] | None = None,
    ) -> str:
        """Verify system bell notification and, if configured/required, email notification."""
        sys_keywords = list(keywords)
        mail_keywords = list(email_keywords) if email_keywords is not None else list(keywords)
        with self.step(f"Verify system notification for {sys_keywords}"):
            sys_msg = self.notifications.wait_for_notification(
                sys_keywords,
                timeout=timeout,
                ignore_ids=ignore_notification_ids,
            )

        mail_wait = email_timeout if email_timeout is not None else cfg.EMAIL_WAIT_TIMEOUT
        email_note = "Email check skipped (email not configured)."
        if self.email_checker.is_configured():
            with self.step(f"Verify email notification for {mail_keywords} (wait up to {mail_wait}s)"):
                ok_mail, mail_msg = self.email_checker.wait_for_email(
                    mail_keywords,
                    timeout=mail_wait,
                    min_received_epoch=min_email_epoch,
                )
                if not ok_mail:
                    raise AssertionError(mail_msg)
                email_note = mail_msg
        elif require_email:
            raise BlockedTest(
                "Configure WORKFLOW_EMAIL_BACKEND=outlook (with WORKFLOW_OUTLOOK_ACCOUNT) "
                "or WORKFLOW_IMAP_* in dms/.env to verify email delivery."
            )

        return f"System notification verified ('{sys_msg}'). {email_note}"

    def snapshot_alert_baseline(self) -> dict[str, object]:
        """Capture current notification IDs, timestamp, and actor so checks only match new alerts."""
        return {
            "notif_ids": self.notifications.snapshot_notification_ids(),
            "epoch": time.time() - 5,
            "actor": self.current_username,
        }

    def open_inbox_case_for_action(
        self,
        action: str,
        process_key: str = "default",
    ) -> tuple[str, dict[str, object]]:
        """Open an Inbox application supporting `action` ('recheck'/'reject'/'query'), initiating one if needed."""
        action_key = action.strip().lower()
        validators = {
            "recheck": self.form.has_recheck_button,
            "reject": self.form.has_reject_button,
            "query": self.form.has_query_composer,
        }
        has_action = validators.get(action_key)
        if has_action is None:
            raise ValueError(f"Unsupported inbox case action '{action}'.")

        process_name = data.get_process_name(process_key).strip()
        if not process_name:
            raise BlockedTest(
                f"Workflow process for '{process_key}' is not configured. "
                f"Set WORKFLOW_PROCESS_{process_key.upper()} in dms/.env."
            )

        self.open_inbox()
        row = self.cases.find_row(process_name)
        if row is not None:
            app_id = CaseFormPage.parse_app_id_from_text(row.text) or row.text.split()[0]
            with self.step(f"Open application '{app_id}' from Inbox"):
                self.cases.open_application(app_id, via="double_click")
            if has_action():
                return app_id, self.snapshot_alert_baseline()

        initiated = self.as_role(
            "initiator",
            lambda: self.initiate_application(process_name=process_name),
        )
        app_id = initiated["app_id"]
        self.open_inbox()
        target = app_id or process_name
        with self.step(f"Open newly initiated application '{target}' from Inbox"):
            self.cases.open_application(target, via="double_click")
            if not app_id:
                app_id = self.form.extract_app_id()
        if not has_action():
            raise SetupError(
                f"Opened application '{app_id}' in Inbox does not expose a '{action_key}' button."
            )
        return app_id, self.snapshot_alert_baseline()

    def _run_case_action(self, title: str, fn: Callable[[], tuple[bool, str]], verb: str) -> str:
        with self.step(title):
            ok, message = fn()
            if not ok:
                raise AssertionError(f"Application {verb} failed: {message}")
        return message

    def recheck_open_case(self, app_id: str, tag: str = "WF") -> str:
        comment = f"Automated recheck {data.unique_tag(tag)}"
        return self._run_case_action(
            f"Recheck application '{app_id}'",
            lambda: self.form.recheck(comment=comment),
            "recheck",
        )

    def reject_open_case(self, app_id: str, tag: str = "WF") -> str:
        comment = f"Automated reject {data.unique_tag(tag)}"
        return self._run_case_action(
            f"Reject application '{app_id}'",
            lambda: self.form.reject(comment=comment),
            "rejection",
        )

    def send_query_on_open_case(
        self,
        app_id: str,
        target_user: str = "",
        tag: str = "WF",
    ) -> tuple[str, str]:
        query_text = f"Automated query {data.unique_tag(tag)}"
        msg = self._run_case_action(
            f"Send query on application '{app_id}'",
            lambda: self.form.send_query(query_text, target_user=target_user),
            "query",
        )
        return query_text, msg

    def open_query_case_for_answer(
        self,
        process_key: str = "default",
    ) -> tuple[str, dict[str, object]]:
        """Open a pending query from /workflow/case/query/ for reply, creating one if empty."""
        process_name = data.get_process_name(process_key).strip()
        self.open_query()
        row = self.cases.find_row(process_name) if process_name else None
        if row is None and self.cases.row_count() > 0:
            row = self.cases.find_first_row()

        if row is None:
            responder_user = self.current_username

            def _create_query() -> str:
                q_app_id, _ = self.open_inbox_case_for_action("query", process_key=process_key)
                self.send_query_on_open_case(q_app_id, target_user=responder_user, tag="WF_SETUP")
                return q_app_id

            created_app_id = self.as_role("approver", _create_query)
            self.open_query()
            row = self.cases.find_row(created_app_id) or self.cases.find_first_row()

        app_id = CaseFormPage.parse_app_id_from_text(row.text) or row.text.split()[0]
        with self.step(f"Open query for application '{app_id}'"):
            self.cases.double_click_row(app_id)
            WebDriverWait(self.driver, 10).until(lambda _d: self.form.has_answer_form())
        return app_id, self.snapshot_alert_baseline()

    def answer_open_query(self, app_id: str, tag: str = "WF") -> tuple[str, str]:
        answer_text = f"Automated query answer {data.unique_tag(tag)}"
        msg = self._run_case_action(
            f"Answer query on application '{app_id}'",
            lambda: self.form.answer_query(answer_text),
            "query answer",
        )
        return answer_text, msg

    def approve_open_case(
        self,
        app_id: str,
        tag: str = "WF",
        fill_defaults: bool = True,
    ) -> str:
        """Optionally fill empty required fields and approve/complete the open application."""
        if fill_defaults:
            self.form.fill_required_fields_defaults(tag=data.unique_tag(tag))
        comment = f"Automated approval {data.unique_tag(tag)}"
        return self._run_case_action(
            f"Approve application '{app_id}'",
            lambda: self.form.submit_or_approve(comment=comment),
            "approval",
        )

    def _find_case_in_inbox(self, app_id: str) -> bool:
        self.open_inbox()
        if self.cases.find_row(app_id) is not None:
            return True
        if self.cases.row_count() > 0:
            try:
                self.cases.search(app_id)
            except LookupError:
                return False
            return self.cases.find_row(app_id) is not None
        return False

    def _resolve_approver_roles(
        self,
        approver_roles: Sequence[str] | None = None,
    ) -> list[tuple[str, str]]:
        if approver_roles is not None:
            candidate_roles = list(approver_roles)
        else:
            candidate_roles = ["approver"]
            for extra_role in ("approver_2", "approver_3"):
                if cfg.env_str(f"WORKFLOW_PROFILE_{extra_role.upper()}_USERNAME"):
                    candidate_roles.append(extra_role)
            if "approver_2" not in candidate_roles:
                other_user = cfg.env_str("OTHER_USERNAME")
                if other_user and cfg.env_str("OTHER_PASSWORD"):
                    candidate_roles.append("approver_2")

        resolved: list[tuple[str, str]] = []
        seen_users: set[str] = set()
        for role_key in candidate_roles:
            profile = get_profile(role_key)
            uname_key = profile.username.strip().casefold()
            if uname_key in seen_users:
                continue
            seen_users.add(uname_key)
            resolved.append((role_key, profile.username))
        return resolved

    def _inspect_application_status(self, app_id: str) -> tuple[str, str]:
        """Inspect `Application Status` and `Current Task User` for `app_id` in initiator's My Participated."""
        self.login_as_role("initiator")
        self.open_participated()
        if self.cases.find_row(app_id) is None and self.cases.row_count() > 0:
            try:
                self.cases.search(app_id)
            except LookupError:
                pass
        if self.cases.find_row(app_id) is None:
            return "", ""

        with self.step(f"Inspect application status for '{app_id}'"):
            self.cases.open_summary(app_id, via="app_id")
            info_text = self.summary.get_general_information()

        status_match = re.search(r"Application Status\s*\n\s*([^\n]+)", info_text, re.I)
        user_match = re.search(r"Current Task User\s*\n\s*([^\n]+)", info_text, re.I)
        status_text = status_match.group(1).strip() if status_match else ""
        current_task_user = user_match.group(1).strip() if user_match else ""
        return status_text, current_task_user

    def complete_application_by_approvers(
        self,
        app_id: str,
        approver_roles: Sequence[str] | None = None,
        tag: str = "WF",
        max_approvals: int = 10,
    ) -> tuple[list[tuple[str, str]], dict[str, object]]:
        """Approve all sequential approver tasks for `app_id`, reassigning unconfigured assignees if permitted."""
        candidates = self._resolve_approver_roles(approver_roles)
        approvals: list[tuple[str, str]] = []
        last_baseline: dict[str, object] = {}
        reassigned_just_now = False
        delegated_users: set[str] = set()

        for _ in range(max_approvals):
            acted = False
            for role_key, _username in candidates:
                self.login_as_role(role_key)
                found = self._find_case_in_inbox(app_id)
                if not found and (not approvals or reassigned_just_now):
                    time.sleep(2)
                    found = self._find_case_in_inbox(app_id)
                if not found:
                    continue

                reassigned_just_now = False
                with self.step(f"Open application '{app_id}' from '{self.current_username}' Inbox"):
                    self.cases.open_application(app_id, via="double_click")
                try:
                    WebDriverWait(self.driver, 5).until(
                        lambda _d: self.form.has_approve_button()
                    )
                except TimeoutException as exc:
                    row = self.cases.find_row(app_id)
                    if row is None:
                        raise SetupError(
                            f"Opened application '{app_id}' in '{self.current_username}' Inbox "
                            "does not expose an Approve/Submit button."
                        ) from exc
                    self.driver.execute_script(
                        "if (window.jQuery) { window.jQuery(arguments[0]).trigger('dblclick'); }",
                        row,
                    )
                    self.cases.wait_for_page_load()
                    self.cases.wait_for_ajax_idle()
                    try:
                        WebDriverWait(self.driver, 10).until(
                            lambda _d: self.form.has_approve_button()
                        )
                    except TimeoutException as retry_exc:
                        raise SetupError(
                            f"Opened application '{app_id}' in '{self.current_username}' Inbox "
                            "does not expose an Approve/Submit button."
                        ) from retry_exc

                last_baseline = self.snapshot_alert_baseline()
                msg = self.approve_open_case(app_id, tag=tag)
                approvals.append((self.current_username, msg))
                acted = True
                break

            if acted:
                continue

            status_text, current_task_user = self._inspect_application_status(app_id)
            if status_text and any(
                w in status_text.casefold() for w in ("complet", "approv", "finish", "done")
            ):
                break
            if not status_text and approvals:
                break

            assignee_note = (
                f" Current Task User: '{current_task_user}'."
                if current_task_user
                else ""
            )
            if reassigned_just_now:
                raise BlockedTest(
                    f"Application '{app_id}' is still '{status_text or 'Pending'}' after reassigning.{assignee_note}"
                )

            candidate_usernames = [uname for _role, uname in candidates]
            user_match = re.search(r"\(([^()]+)\)\s*$", current_task_user)
            assignee_username = user_match.group(1).strip() if user_match else ""
            if (
                assignee_username
                and assignee_username.casefold() not in {u.casefold() for u in candidate_usernames}
                and assignee_username.casefold() not in delegated_users
            ):
                try:
                    self.setup_temporary_managed_delegation(
                        assignee_username,
                        delegatee_role=[r for r, _u in candidates] + ["delegatee"],
                        send_pending_task=False,
                    )
                    delegated_users.add(assignee_username.casefold())
                except Exception as exc:
                    print(
                        f"   [Warning] Managed delegation setup for '{assignee_username}' skipped: {short(exc)}"
                    )

            try:
                self.login_as_role("approver")
                self.reassign_application_to_user(app_id, candidate_usernames)
                reassigned_just_now = True
                continue
            except Exception as exc:
                raise BlockedTest(
                    f"Application '{app_id}' is still '{status_text or 'Pending'}' after exhausting "
                    f"configured approvers.{assignee_note} Reassignment to {candidate_usernames} failed: {short(exc)}"
                ) from exc

        if not approvals:
            raise SetupError(
                f"Initiated application '{app_id}' was not found in any approver Inbox."
            )
        if len(approvals) >= max_approvals and self._find_case_in_inbox(app_id):
            raise SetupError(
                f"Application '{app_id}' still remained in Inbox after {max_approvals} approval steps."
            )
        return approvals, last_baseline

    def verify_new_notification(
        self,
        keyword: str | Sequence[str],
        baseline: dict[str, object] | None = None,
        email_keywords: Sequence[str] | None = None,
    ) -> str:
        """Verify a newly arrived system & email notification using an optional pre-action baseline."""
        ignore_ids = None
        min_epoch = None
        if baseline:
            actor = str(baseline.get("actor") or "").strip().casefold()
            if actor and actor == self.current_username.strip().casefold():
                raw_ids = baseline.get("notif_ids")
                if isinstance(raw_ids, set):
                    ignore_ids = raw_ids
            raw_epoch = baseline.get("epoch")
            if isinstance(raw_epoch, (int, float)):
                min_epoch = float(raw_epoch)

        sys_keywords = [keyword] if isinstance(keyword, str) else list(keyword)
        return self.verify_system_and_email_notification(
            keywords=sys_keywords,
            require_email=cfg.require_email_check(),
            ignore_notification_ids=ignore_ids,
            min_email_epoch=min_epoch,
            email_keywords=email_keywords,
        )


# =============================================================================
# 2. Browser, Screenshot & Allure Diagnostics
# =============================================================================

def create_allure_reporter() -> AllureReporter:
    return AllureReporter(ALLURE_RESULTS_DIR)


def start_browser(timeout: int = cfg.DEFAULT_TIMEOUT) -> tuple[WebDriver, WebDriverWait]:
    options = Options()
    options.add_argument("--disable-notifications")
    options.add_experimental_option(
        "prefs",
        {
            "download.default_directory": os.path.abspath(DOWNLOAD_DIR),
            "download.prompt_for_download": False,
            "profile.default_content_setting_values.automatic_downloads": 1,
            "safebrowsing.enabled": True,
        },
    )
    if is_headless():
        options.add_argument("--headless=new")
        options.add_argument("--window-size=1920,1080")

    driver = webdriver.Chrome(options=options)
    if not is_headless():
        driver.maximize_window()

    wait = WebDriverWait(
        driver,
        timeout,
        ignored_exceptions=(NoSuchElementException, StaleElementReferenceException),
    )
    return driver, wait


def save_shot(
    driver: WebDriver,
    test_case_id: str,
    slug: str,
    result: str,
    reporter: AllureReporter | None = None,
) -> str:
    tc_id = str(test_case_id).strip()
    tc_folder = Path(SCREENSHOT_DIR).resolve() / tc_id
    tc_folder.mkdir(parents=True, exist_ok=True)

    file_path = (tc_folder / f"{tc_id}_{slug}_{result}.png").resolve()
    driver.save_screenshot(str(file_path))
    _LAST_SAVED_SHOTS.setdefault(tc_id, []).append(str(file_path))
    print(f"   [Screenshot saved]: {file_path}")

    if reporter and reporter.test_uuid:
        reporter.attach_file(
            file_path,
            name=f"{tc_id} ({slug} - {result}) Screenshot",
            attachment_type=AttachmentType.PNG,
        )
    return str(file_path)


def attach_failure_diagnostics(
    driver: WebDriver | None,
    slug: str = "error",
    tb_text: str = "",
    reporter: AllureReporter | None = None,
) -> None:
    if not (reporter and reporter.test_uuid):
        return
    if driver:
        try:
            reporter.attach_html(driver.page_source, f"Failure Page DOM ({slug})")
        except Exception:
            pass
    if tb_text:
        reporter.attach_text(tb_text, f"Python Traceback ({slug})")


def short(error: BaseException) -> str:
    lines = str(error).splitlines()
    first = lines[0].strip()[:140] if lines else ""
    if not first or first.rstrip(":").lower() == "message":
        try:
            frames = [
                f for f in traceback.extract_tb(error.__traceback__)
                if "site-packages" not in f.filename
                and f.name not in ("run_workflow_test", "<module>", "<lambda>")
            ]
            if frames:
                chain = " > ".join(f.name for f in frames)
                first = f"happened in {chain} (line {frames[-1].lineno})"
        except Exception:
            pass
    return f"{type(error).__name__}: {first}"


# =============================================================================
# 3. Excel Validation & Result Reporting
# =============================================================================

def _active_excel_and_sheet() -> tuple[str, str]:
    try:
        return _config_active_excel_and_sheet()
    except WorkflowConfigError as exc:
        raise SetupError(str(exc)) from exc


def _find_row_and_columns(ws, test_case_id: str) -> tuple[int | None, dict[str, int | None]]:
    headers: dict[int, str] = {}
    for h_row in (HEADER_ROW, 1, 2, 3, 5):
        for col in range(1, ws.max_column + 1):
            text = str(ws.cell(h_row, col).value or "").strip().lower()
            if text:
                headers[col] = text
        if any("status" in t or "actual" in t for t in headers.values()):
            break
        headers.clear()

    def _col_of(*keywords: str) -> int | None:
        for kw in keywords:
            if not kw:
                continue
            for col, text in headers.items():
                if kw in text:
                    return col
        return None

    columns = {
        "actual": _col_of("actual"),
        "status": _col_of("status"),
        "evidence": _col_of(EVIDENCE_HEADER, "remark", "evidence", "screenshot", "screen shot"),
        "date": _col_of("date"),
        "tester": _col_of("tester"),
    }

    target_id = str(test_case_id).strip().casefold()
    target_row = next(
        (
            r for r in range(1, ws.max_row + 1)
            if str(ws.cell(r, 1).value or "").strip().casefold() == target_id
        ),
        None,
    )
    return target_row, columns


def _resolve_latest_screenshot(
    test_case_id: str, shot_paths: Sequence[str] | None = None
) -> str | None:
    tc_id = str(test_case_id).strip()
    candidates = list(shot_paths or []) or list(_LAST_SAVED_SHOTS.get(tc_id, []))
    valid = [str(Path(p).resolve()) for p in candidates if p and Path(p).is_file()]

    if not valid:
        tc_folder = Path(SCREENSHOT_DIR).resolve() / tc_id
        if tc_folder.is_dir():
            pngs = sorted(tc_folder.glob("*.png"), key=lambda item: item.stat().st_mtime)
            valid = [str(p.resolve()) for p in pngs]

    if not valid:
        return None
    fail_shots = [p for p in valid if "_FAIL.png" in p]
    return fail_shots[-1] if fail_shots else valid[-1]


def check_excel_ready(test_case_id: str) -> None:
    excel_path, sheet_name = _active_excel_and_sheet()
    print(f"Checking Excel: {excel_path} [Sheet: {sheet_name}] for {test_case_id}")
    wb = openpyxl.load_workbook(excel_path)
    ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
    row, columns = _find_row_and_columns(ws, test_case_id)
    if row is None:
        raise SetupError(
            f"{test_case_id} not found in column A of sheet '{ws.title}' in {excel_path}"
        )
    missing = [k for k, v in columns.items() if v is None]
    print(f"Row {row} found in '{ws.title}'. Missing columns: {missing or 'none'}")
    try:
        with open(excel_path, "ab"):
            pass
    except PermissionError as exc:
        raise SetupError("Close the Excel file first, then run again.") from exc


def write_result(
    test_case_id: str,
    actual: str,
    status: str,
    shot_paths: Sequence[str] | None = None,
) -> None:
    excel_path, sheet_name = _active_excel_and_sheet()
    wb = openpyxl.load_workbook(excel_path)
    ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
    row, columns = _find_row_and_columns(ws, test_case_id)
    if row is None:
        print(f"[!] Warning: Row for {test_case_id} not found in sheet '{ws.title}'")
        return

    shot_file = _resolve_latest_screenshot(test_case_id, shot_paths)
    target_link = os.path.abspath(shot_file) if shot_file else EVIDENCE_LINK
    display_text = os.path.basename(shot_file) if shot_file else "Evidence Doc"

    values = {
        "actual": actual,
        "status": status,
        "evidence": display_text,
        "date": datetime.now().strftime("%d-%b-%Y"),
        "tester": os.getenv("TESTER_NAME") or TESTER_NAME,
    }
    for key, col in columns.items():
        if col:
            ws.cell(row, col).value = values[key]

    if columns["evidence"] and target_link:
        cell = ws.cell(row, columns["evidence"])
        cell.value = display_text
        cell.hyperlink = target_link
        cell.style = "Hyperlink"

    wb.save(excel_path)
    print(f"Saved to: {os.path.abspath(excel_path)}  (sheet '{ws.title}', row {row})")


# =============================================================================
# 4. Unified Test Runner (called by every wfXXX_*.py script)
# =============================================================================

def _parse_docstring(doc: str | None, fallback_title: str) -> tuple[str, str]:
    lines = [line.strip() for line in (doc or "").strip().splitlines() if line.strip()]
    if not lines:
        return fallback_title, fallback_title
    first = lines[0]
    if first.upper().startswith("WF-TC") and ":" in first:
        title = first.split(":", 1)[1].strip()
    elif first.upper().startswith("WF-TC") and len(lines) > 1:
        parts = first.split(None, 1)
        title = parts[1].strip() if len(parts) > 1 else lines[1]
    else:
        title = first
    return title, "\n".join(lines)


def _run_scenarios(
    session: WorkflowSession,
    driver: WebDriver,
    reporter: AllureReporter,
    test_case_id: str,
    scenarios: Sequence[tuple[str, Callable[[WorkflowSession], tuple[bool, str]]]],
    shot_paths: list[str],
    failed_shots: list[str],
) -> tuple[str, str, str, BaseException | None]:
    results: list[tuple[str, bool, str]] = []
    status = "failed"
    last_error: BaseException | None = None

    for label, scenario_fn in scenarios:
        slug = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_") or "step"
        ok = False
        msg = ""
        try:
            with reporter.step(label):
                ok, msg = scenario_fn(session)
                if not ok:
                    raise AssertionError(msg)
            shot_file = save_shot(driver, test_case_id, slug, "PASS", reporter)
            shot_paths.append(shot_file)
        except (WorkflowConfigError, BlockedTest):
            raise
        except (SetupError, LoginError) as setup_exc:
            msg = str(setup_exc)
            shown = session.cases.popup_text()
            if shown and shown.lower() not in msg.lower():
                msg += f" - page said: {shown}"
            shot_file = save_shot(driver, test_case_id, slug, "FAIL", reporter)
            shot_paths.append(shot_file)
            failed_shots.append(shot_file)
            attach_failure_diagnostics(driver, slug, traceback.format_exc(), reporter)
            raise SetupError(f"{label}: {msg}") from setup_exc
        except AssertionError as assert_exc:
            last_error = assert_exc
            ok, msg = False, str(assert_exc)
            shown = session.cases.popup_text()
            if shown and shown.lower() not in msg.lower():
                msg += f" - page said: {shown}"
            shot_file = save_shot(driver, test_case_id, slug, "FAIL", reporter)
            shot_paths.append(shot_file)
            failed_shots.append(shot_file)
            attach_failure_diagnostics(driver, slug, traceback.format_exc(), reporter)
        except Exception as exc:
            last_error = exc
            status = "broken"
            ok, msg = False, short(exc)
            shown = session.cases.popup_text()
            if shown and shown.lower() not in msg.lower():
                msg += f" - page said: {shown}"
            shot_file = save_shot(driver, test_case_id, slug, "FAIL", reporter)
            shot_paths.append(shot_file)
            failed_shots.append(shot_file)
            attach_failure_diagnostics(driver, slug, traceback.format_exc(), reporter)

        print(f"{label:28} -> {'PASS' if ok else 'FAIL'} ({msg})")
        results.append((label, ok, msg))

    if results and all(ok for _, ok, _ in results):
        status = "passed"
        excel_status = "Pass"
    else:
        excel_status = "Fail"
        if status != "broken":
            status = "failed"

    if len(results) == 1:
        actual = results[0][2]
    else:
        actual = ". ".join(
            f"{lbl}: {'OK' if ok else 'FAILED'} - {msg}" for lbl, ok, msg in results
        )
    return status, excel_status, actual, last_error


def run_workflow_test(
    test_case_id: str,
    test_fn: Callable[[WorkflowSession], str] | Sequence[tuple[str, Callable[[WorkflowSession], tuple[bool, str]]]],
    route: str = cfg.ROUTE_INBOX,
    doc: str | None = None,
    feature: str | None = None,
    required_env: Sequence[tuple[str, str]] = (),
    required_roles: Sequence[str] = (),
    required_process_key: str | None = None,
    auto_login_role: str | None = None,
) -> None:
    """Execute a Workflow test (single callable or multi-scenario list) with POM, Allure, and Excel reporting."""
    os.chdir(WORKFLOW_DIR)
    os.environ.setdefault("SHEET_NAME", SHEET_NAME)

    fallback_doc = test_fn.__doc__ if callable(test_fn) else None
    title, description = _parse_docstring(doc or fallback_doc, test_case_id)
    page_link = route_url(route) if BASE_URL else ""
    reporter = create_allure_reporter()
    reporter.start_test(test_case_id, title, feature or title, description, page_link)

    driver: WebDriver | None = None
    session: WorkflowSession | None = None
    status = "failed"
    excel_status = "Fail"
    actual = ""
    shot_paths: list[str] = []
    failed_shots: list[str] = []
    error: BaseException | None = None

    try:
        # 1. Pre-validate environment, role credentials, and Excel row BEFORE launching Chrome
        if required_env or required_roles or required_process_key:
            with reporter.step("Validate required Workflow configuration & accounts"):
                for role_key in required_roles:
                    get_profile(role_key)
                if required_process_key and not data.get_process_name(required_process_key):
                    require_env(
                        f"WORKFLOW_PROCESS_{required_process_key.upper()}",
                        "(name of an active workflow process)",
                    )
                for var_name, hint in required_env:
                    require_env(var_name, hint)

        with reporter.step(f"Validate Excel worksheet row for {test_case_id}"):
            check_excel_ready(test_case_id)

        # 2. Launch browser
        with reporter.step("Launch Chrome WebDriver"):
            driver, wait = start_browser()

        session = WorkflowSession(driver, wait, reporter)
        if auto_login_role:
            session.login_as_role(auto_login_role)

        # 3. Execute single test function or multi-scenario sequence
        if callable(test_fn):
            actual = test_fn(session)
            status = "passed"
            excel_status = "Pass"
            with reporter.step("Capture passing screenshot evidence"):
                shot_paths.append(save_shot(driver, test_case_id, "workflow", "PASS", reporter))
        else:
            status, excel_status, actual, error = _run_scenarios(
                session, driver, reporter, test_case_id, test_fn, shot_paths, failed_shots
            )

    except (WorkflowConfigError, BlockedTest) as exc:
        error = exc
        status = "skipped"
        excel_status = "Blocked"
        actual = f"Blocked - {exc}"
        if driver:
            try:
                shot_paths.append(save_shot(driver, test_case_id, "workflow", "BLOCKED", reporter))
            except Exception:
                pass
        reporter.attach_text(actual, "Execution prerequisite")

    except (SetupError, LoginError, SystemExit) as exc:
        error = exc
        status = "broken"
        excel_status = "Fail"
        actual = f"Setup failed - {short(exc)}"
        if driver and not failed_shots:
            try:
                shot_file = save_shot(driver, test_case_id, "setup", "FAIL", reporter)
                failed_shots.append(shot_file)
            except Exception:
                pass
        attach_failure_diagnostics(driver, "setup", traceback.format_exc(), reporter)

    except Exception as exc:
        error = exc
        actual = short(exc)
        status = "failed" if isinstance(exc, AssertionError) else "broken"
        excel_status = "Fail"
        if driver:
            try:
                shot_file = save_shot(driver, test_case_id, "workflow", "FAIL", reporter)
                failed_shots.append(shot_file)
            except Exception:
                pass
        attach_failure_diagnostics(driver, "workflow", traceback.format_exc(), reporter)

    finally:
        if session is not None:
            session.run_cleanups()
        if driver:
            try:
                driver.quit()
            except Exception:
                pass
        try:
            with reporter.step(f"Write '{excel_status}' result to Excel"):
                chosen_shots = failed_shots if failed_shots else shot_paths
                write_result(test_case_id, actual, excel_status, shot_paths=chosen_shots)
        except Exception as excel_error:
            print(f"[!] Excel update failed: {excel_error}", flush=True)
            reporter.attach_text(
                f"Excel update failed: {excel_error}\n{traceback.format_exc()}",
                "Excel reporting error",
            )
            if status == "passed":
                status = "broken"
                actual += f" | Excel reporting failed: {excel_error}"

        reporter.finish(status, actual, error)

    print(f"\n{test_case_id}: {excel_status} - {actual}")
    if status in ("failed", "broken"):
        raise SystemExit(1)
    if status == "skipped":
        raise SystemExit(2)
