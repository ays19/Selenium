"""Reusable multi-step Workflow business flows composed into WorkflowSession."""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
import re
import time
from typing import Callable, Sequence

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.support.ui import WebDriverWait

from workflow import workflow_config as cfg
from workflow import workflow_data as data
from workflow.pages import CaseFormPage, SetupError


class BlockedTest(RuntimeError):
    """Raised when required Workflow test data, processes, or accounts are missing."""


@dataclass
class PendingEmailWatch:
    """Represents a background email verification task running concurrently with UI steps."""

    keywords: list[str]
    timeout: int
    executor: ThreadPoolExecutor
    future: Future[tuple[bool, str]]
    on_close: Callable[[], None] | None = None

    def close(self) -> None:
        if self.on_close is not None:
            try:
                self.on_close()
            except Exception:
                pass
        self.executor.shutdown(wait=False, cancel_futures=True)


class WorkflowFlowsMixin:
    """High-level Workflow domain flows (initiation, inbox actions, delegation, completion, alerts)."""

    # ------------------------------------------------------------------
    # Queue & Admin Page Navigation
    # ------------------------------------------------------------------

    def open_queue(self, route: str, label: str = "") -> None:
        title = label or route
        with self.step(f"Open Workflow queue ({title})"):
            self.cases.open_queue(cfg.BASE_URL, route)

    def ensure_on_queue(self, route: str, label: str = "", force_reload: bool = False) -> None:
        """Skip redundant full-page reload when already on `route` with a visible queue DataTable and no open eForm."""
        if not force_reload:
            try:
                cur = (self.driver.current_url or "").split("?", 1)[0].split("#", 1)[0].rstrip("/").casefold()
                wanted = route.rstrip("/").casefold()
                if wanted and cur.endswith(wanted):
                    eform_open = bool(
                        self.form.visible_elements(*self.form.EFORM_LOCATOR)
                        or self.form.visible_elements(*self.form.SUBMIT_BTN_LOCATOR)
                    )
                    has_queue_table = False if eform_open else bool(
                        self.driver.execute_script(
                            "var nodes = document.querySelectorAll("
                            "'.dataTables_scrollBody table, table.dataTable, .dataTables_wrapper table');"
                            "for (var i = 0; i < nodes.length; i++) {"
                            "  var tbl = nodes[i];"
                            "  if (tbl.closest('.dataTables_scrollHead')) continue;"
                            "  if (!tbl.getClientRects().length) continue;"
                            "  var st = window.getComputedStyle(tbl);"
                            "  if (!st || st.display === 'none' || st.visibility === 'hidden') continue;"
                            "  return true;"
                            "}"
                            "return false;"
                        )
                    )
                    if has_queue_table:
                        self.cases.wait_for_ajax_idle(timeout=5)
                        return
            except Exception:
                pass
        self.open_queue(route, label)

    def open_inbox(self) -> None:
        self.open_queue(cfg.ROUTE_INBOX, "Inbox")

    def open_draft(self) -> None:
        self.open_queue(cfg.ROUTE_DRAFT, "Draft")

    def open_query(self) -> None:
        self.open_queue(cfg.ROUTE_QUERY, "Query")

    def open_overdue(self) -> None:
        self.open_queue(cfg.ROUTE_OVERDUE, "Overdue")

    def open_unclaimed(self) -> None:
        self.open_queue(cfg.ROUTE_UNCLAIMED, "Unclaimed")

    def open_participated(self) -> None:
        self.open_queue(cfg.ROUTE_PARTICIPATED, "My Participated")

    def open_new_case(self) -> None:
        with self.step("Open New Case initiation page"):
            self.form.open_new_case_page(cfg.BASE_URL, cfg.ROUTE_NEW_CASE)

    def open_self_delegation(self) -> None:
        with self.step("Open Manage Delegatee page"):
            self.delegation.open_self_delegation(cfg.BASE_URL, cfg.ROUTE_SELF_DELEGATION)

    def open_manage_delegation(self) -> None:
        with self.step("Open Admin Manage Delegation page"):
            self.delegation.open_manage_delegation(cfg.BASE_URL, cfg.ROUTE_MANAGE_DELEGATION)

    def open_reassign(self) -> None:
        with self.step("Open User Reassign page"):
            self.reassign.open_reassign_page(cfg.BASE_URL, cfg.ROUTE_REASSIGN)

    # ------------------------------------------------------------------
    # Delegation & Reassignment Flows
    # ------------------------------------------------------------------

    def setup_temporary_delegation(
        self,
        delegator_role: str = "approver",
        delegatee_role: str = "delegatee",
    ) -> tuple[str, str]:
        """Ensure an active self-delegation exists from `delegator_role` to `delegatee_role`, registering cleanup."""
        delegator = cfg.get_profile(delegator_role).username
        delegatee = cfg.get_profile(delegatee_role).username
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
            self.delegation.open_self_delegation(cfg.BASE_URL, cfg.ROUTE_SELF_DELEGATION)
            revoked, revoke_msg = self.delegation.revoke_active_self_delegation(delegatee)
            if not revoked:
                raise RuntimeError(revoke_msg)

        self.register_cleanup(f"revoke delegation {delegator} -> {delegatee}", _cleanup)
        return delegator, delegatee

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
                uname = cfg.get_profile(rkey).username
            except cfg.WorkflowConfigError:
                continue
            if uname.strip().casefold() != self.current_username.strip().casefold():
                delegatee = uname
                break
        if not delegatee and role_candidates:
            delegatee = cfg.get_profile(role_candidates[0]).username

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
            self.delegation.open_manage_delegation(cfg.BASE_URL, cfg.ROUTE_MANAGE_DELEGATION)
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

    # ------------------------------------------------------------------
    # Initiation & Case Actions
    # ------------------------------------------------------------------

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

    # ------------------------------------------------------------------
    # Concurrent Email & System Notification Verification
    # ------------------------------------------------------------------

    def snapshot_alert_baseline(self) -> dict[str, object]:
        """Capture current notification IDs, timestamp, and actor so checks only match newly created alerts."""
        return {
            "notif_ids": self.notifications.snapshot_notification_ids(),
            "epoch": time.time() - 0.5,
            "actor": self.current_username,
        }

    def start_email_watch(
        self,
        keywords: Sequence[str],
        email_timeout: int | None = None,
        min_email_epoch: float | None = None,
        expected_recipient: str = "",
        any_keywords: Sequence[str] = (),
    ) -> PendingEmailWatch | None:
        """Start background email polling so it overlaps with user switching and UI bell verification."""
        if not self.email_checker.is_configured():
            return None
        mail_wait = email_timeout if email_timeout is not None else cfg.EMAIL_WAIT_TIMEOUT
        mail_keywords = [k for k in keywords if k]
        any_kw = [k for k in any_keywords if k]
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="wf-email")
        future = executor.submit(
            self.email_checker.wait_for_email,
            mail_keywords,
            timeout=mail_wait,
            min_received_epoch=min_email_epoch,
            expected_recipient=expected_recipient,
            any_keywords=any_kw,
        )
        watch = PendingEmailWatch(
            keywords=mail_keywords,
            timeout=mail_wait,
            executor=executor,
            future=future,
            on_close=self.email_checker.terminate_active_polls,
        )
        self._active_email_watches.append(watch)
        return watch

    def verify_system_and_email_notification(
        self,
        keywords: Sequence[str],
        require_email: bool = False,
        timeout: int = 25,
        email_timeout: int | None = None,
        ignore_notification_ids: set[str] | None = None,
        min_email_epoch: float | None = None,
        email_keywords: Sequence[str] | None = None,
        email_watch: PendingEmailWatch | None = None,
        expected_recipient: str = "",
    ) -> str:
        """Verify system bell notification and email notification concurrently."""
        sys_keywords = [k for k in keywords if k]
        mail_keywords = [
            k for k in (email_keywords if email_keywords is not None else sys_keywords) if k
        ]
        mail_wait = email_timeout if email_timeout is not None else cfg.EMAIL_WAIT_TIMEOUT

        owned_watch = False
        watch = email_watch
        if watch is None and self.email_checker.is_configured():
            watch = self.start_email_watch(
                mail_keywords,
                email_timeout=mail_wait,
                min_email_epoch=min_email_epoch,
                expected_recipient=expected_recipient,
            )
            owned_watch = True

        try:
            with self.step(f"Verify system notification for {sys_keywords}"):
                sys_msg = self.notifications.wait_for_notification(
                    sys_keywords,
                    timeout=timeout,
                    ignore_ids=ignore_notification_ids,
                )

            email_note = "Email check skipped (email not configured)."
            if watch is not None:
                with self.step(
                    f"Verify email notification for {watch.keywords} (wait up to {watch.timeout}s)"
                ):
                    ok_mail, mail_msg = watch.future.result(timeout=watch.timeout + 35)
                    if not ok_mail:
                        raise AssertionError(mail_msg)
                    email_note = mail_msg
            elif require_email:
                raise BlockedTest(
                    "Configure WORKFLOW_EMAIL_BACKEND=outlook (with WORKFLOW_OUTLOOK_ACCOUNT) "
                    "or WORKFLOW_IMAP_* in dms/.env to verify email delivery."
                )
            return f"System notification verified ('{sys_msg}'). {email_note}"
        finally:
            if watch is not None and (owned_watch or watch in self._active_email_watches):
                watch.close()
                if watch in self._active_email_watches:
                    self._active_email_watches.remove(watch)

    def verify_new_notification(
        self,
        keyword: str | Sequence[str],
        baseline: dict[str, object] | None = None,
        email_keywords: Sequence[str] | None = None,
        email_watch: PendingEmailWatch | None = None,
        expected_recipient: str = "",
    ) -> str:
        """Verify a newly arrived system & email notification using a pre-action baseline."""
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
            email_watch=email_watch,
            expected_recipient=expected_recipient,
        )

    def verify_event_notification(
        self,
        event_key: str,
        app_id: str,
        baseline: dict[str, object] | None = None,
        email_watch: PendingEmailWatch | None = None,
    ) -> str:
        """Verify event-specific system + email notifications using `workflow_data.NOTIFICATION_EVENT_KEYWORDS`."""
        sys_kw = data.build_notification_keywords(event_key, app_id, channel="system")
        mail_kw = data.build_notification_keywords(event_key, app_id, channel="email")
        return self.verify_new_notification(
            sys_kw,
            baseline=baseline,
            email_keywords=mail_kw,
            email_watch=email_watch,
        )

    # ------------------------------------------------------------------
    # Case Preparation & Reusable Notification Test Flows
    # ------------------------------------------------------------------

    def _find_case_in_inbox(self, app_id: str, retry_timeout: float = 0.0) -> bool:
        """Check current user's Inbox for `app_id`, optionally polling briefly after routing."""
        def _lookup() -> bool:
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

        if _lookup():
            return True
        if retry_timeout <= 0:
            return False

        deadline = time.monotonic() + retry_timeout
        while time.monotonic() < deadline:
            if _lookup():
                return True
        return False

    def open_inbox_case_for_action(
        self,
        action: str,
        process_key: str = "default",
        fresh: bool | None = None,
        tag: str = "WF",
    ) -> tuple[str, dict[str, object]]:
        """Open an Inbox application supporting `action` ('approve'/'recheck'/'reject'/'query'), initiating a fresh one by default."""
        action_key = action.strip().lower()
        validators = {
            "approve": self.form.has_approve_button,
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

        use_fresh = (not cfg.reuse_inbox_case()) if fresh is None else fresh
        if not use_fresh:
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
            lambda: self.initiate_application(
                process_name=process_name,
                tag=data.unique_tag(tag),
            ),
        )
        app_id = initiated["app_id"]
        if not self._find_case_in_inbox(app_id, retry_timeout=4.0):
            raise SetupError(
                f"Newly initiated application '{app_id}' was not found in '{self.current_username}' Inbox."
            )

        target = app_id or process_name
        with self.step(f"Open newly initiated application '{target}' from Inbox"):
            self.cases.open_application(target, via="double_click")
            if not app_id:
                app_id = self.form.extract_app_id()
        if not has_action():
            raise SetupError(
                f"Opened application '{app_id}' in Inbox does not expose a '{action_key}' button."
            )
        # Ensure baseline timestamp is strictly after initiation so action emails cannot collide with initiate mail
        time.sleep(1.0)
        return app_id, self.snapshot_alert_baseline()

    def run_inbox_action_notification_flow(
        self,
        action: str,
        recipient_role: str,
        event_key: str,
        tag: str,
        target_user_role: str = "",
        process_key: str = "default",
    ) -> dict[str, str]:
        """Shared flow for Inbox action -> recipient system & email notification tests (WF-TC186..188)."""
        approver = self.login_as_role("approver")
        app_id, baseline = self.open_inbox_case_for_action(
            action,
            process_key=process_key,
            tag=tag,
        )

        action_key = action.strip().lower()
        if action_key == "recheck":
            action_msg = self.recheck_open_case(app_id, tag=tag)
        elif action_key == "reject":
            action_msg = self.reject_open_case(app_id, tag=tag)
        elif action_key == "query":
            target_user = (
                cfg.get_profile(target_user_role).username
                if target_user_role
                else ""
            )
            _q_text, action_msg = self.send_query_on_open_case(
                app_id, target_user=target_user, tag=tag
            )
        else:
            raise ValueError(f"Unsupported inbox action '{action}'.")

        # Start email watch immediately so it runs concurrently with role switch & bell check
        mail_kw = data.build_notification_keywords(event_key, app_id, channel="email")
        email_watch = self.start_email_watch(
            mail_kw,
            min_email_epoch=float(baseline["epoch"]),
        )

        recipient = self.login_as_role(recipient_role)
        notify_summary = self.verify_event_notification(
            event_key,
            app_id,
            baseline=baseline,
            email_watch=email_watch,
        )
        return {
            "actor": approver,
            "app_id": app_id,
            "action_msg": action_msg,
            "recipient": recipient,
            "notify_summary": notify_summary,
        }

    def open_query_case_for_answer(
        self,
        process_key: str = "default",
        fresh: bool | None = None,
        tag: str = "WF",
    ) -> tuple[str, dict[str, object]]:
        """Open a pending query from /workflow/case/query/ for reply, creating an isolated one by default."""
        process_name = data.get_process_name(process_key).strip()
        use_fresh = (not cfg.reuse_inbox_case()) if fresh is None else fresh
        row = None

        if not use_fresh:
            self.open_query()
            row = self.cases.find_row(process_name) if process_name else None
            if row is None and self.cases.row_count() > 0:
                row = self.cases.find_first_row()

        if row is None:
            responder_user = self.current_username

            def _create_query() -> str:
                q_app_id, _ = self.open_inbox_case_for_action(
                    "query", process_key=process_key, fresh=True, tag=tag
                )
                self.send_query_on_open_case(
                    q_app_id, target_user=responder_user, tag=f"{tag}_Q"
                )
                return q_app_id

            created_app_id = self.as_role("approver", _create_query)
            self.open_query()
            row = self.cases.find_row(created_app_id)
            if row is None and self.cases.row_count() > 0:
                try:
                    self.cases.search(created_app_id)
                except LookupError:
                    pass
                row = self.cases.find_row(created_app_id)
            if row is None:
                raise SetupError(
                    f"Newly created query for App ID '{created_app_id}' was not found in Query queue."
                )

        app_id = CaseFormPage.parse_app_id_from_text(row.text) or row.text.split()[0]
        with self.step(f"Open query for application '{app_id}'"):
            self.cases.double_click_row(app_id)
            WebDriverWait(self.driver, 10, poll_frequency=0.2).until(
                lambda _d: self.form.has_answer_form()
            )
        return app_id, self.snapshot_alert_baseline()

    # ------------------------------------------------------------------
    # Multi-Step Approval & Completion Flow (WF-TC191)
    # ------------------------------------------------------------------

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
            profile = cfg.get_profile(role_key)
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

    def _open_case_for_approval(self, app_id: str) -> None:
        with self.step(f"Open application '{app_id}' from '{self.current_username}' Inbox"):
            self.cases.open_application(app_id, via="double_click")
        try:
            WebDriverWait(self.driver, 5, poll_frequency=0.2).until(
                lambda _d: self.form.has_approve_button()
            )
            return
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
                WebDriverWait(self.driver, 10, poll_frequency=0.2).until(
                    lambda _d: self.form.has_approve_button()
                )
            except TimeoutException as retry_exc:
                raise SetupError(
                    f"Opened application '{app_id}' in '{self.current_username}' Inbox "
                    "does not expose an Approve/Submit button."
                ) from retry_exc

    @staticmethod
    def _parse_next_user_from_message(message: str) -> str:
        """Extract username from Robo2mation routing toast, e.g. 'Next User: Full Name(username)'."""
        match = re.search(r"Next\s+User\s*:[^\n()]*\(([^()]+)\)", message or "", re.I)
        return match.group(1).strip() if match else ""

    def complete_application_by_approvers(
        self,
        app_id: str,
        approver_roles: Sequence[str] | None = None,
        tag: str = "WF",
        max_approvals: int = 10,
        allow_reassign: bool | None = None,
    ) -> tuple[list[tuple[str, str]], dict[str, object]]:
        """Approve all sequential approver tasks for `app_id`, minimizing redundant role switches."""
        candidates = self._resolve_approver_roles(approver_roles)
        candidate_by_user = {uname.strip().casefold(): rkey for rkey, uname in candidates}
        can_reassign = cfg.allow_approver_reassign() if allow_reassign is None else allow_reassign
        approvals: list[tuple[str, str]] = []
        last_baseline: dict[str, object] = {}
        reassigned_just_now = False
        delegated_users: set[str] = set()
        preferred_role: str | None = candidates[0][0] if candidates else None
        known_unconfigured_assignee: str = ""

        for _ in range(max_approvals):
            acted = False
            if not known_unconfigured_assignee:
                # Try preferred/last-active approver first to avoid unnecessary role switching
                ordered_candidates = sorted(
                    candidates,
                    key=lambda item: 0 if item[0] == preferred_role else 1,
                )
                for role_key, _username in ordered_candidates:
                    self.login_as_role(role_key)
                    retry_s = 3.0 if (not approvals or reassigned_just_now) else 0.0
                    if not self._find_case_in_inbox(app_id, retry_timeout=retry_s):
                        continue

                    reassigned_just_now = False
                    self._open_case_for_approval(app_id)
                    last_baseline = self.snapshot_alert_baseline()
                    msg = self.approve_open_case(app_id, tag=tag)
                    approvals.append((self.current_username, msg))
                    acted = True

                    # Use the server's routing toast to skip unnecessary Inbox / Summary lookups
                    next_user = self._parse_next_user_from_message(msg)
                    if next_user:
                        next_role = candidate_by_user.get(next_user.casefold())
                        if next_role:
                            preferred_role = next_role
                        else:
                            known_unconfigured_assignee = next_user
                    elif any(w in msg.casefold() for w in ("complet", "finish")):
                        return approvals, last_baseline
                    else:
                        preferred_role = role_key
                    break

            if acted and not known_unconfigured_assignee:
                continue

            if known_unconfigured_assignee:
                status_text = "Pending"
                current_task_user = f"({known_unconfigured_assignee})"
                assignee_username = known_unconfigured_assignee
                known_unconfigured_assignee = ""
            else:
                status_text, current_task_user = self._inspect_application_status(app_id)
                if status_text and any(
                    w in status_text.casefold() for w in ("complet", "approv", "finish", "done")
                ):
                    break
                if not status_text and approvals:
                    break
                user_match = re.search(r"\(([^()]+)\)\s*$", current_task_user)
                assignee_username = user_match.group(1).strip() if user_match else ""

            assignee_note = (
                f" Current Task User: '{current_task_user}'."
                if current_task_user
                else ""
            )
            if not can_reassign:
                raise BlockedTest(
                    f"Application '{app_id}' is still '{status_text or 'Pending'}' after exhausting "
                    f"configured approvers.{assignee_note} Configure the next approver profile in dms/.env "
                    "or set WORKFLOW_ALLOW_APPROVER_REASSIGN=true."
                )
            if reassigned_just_now:
                raise BlockedTest(
                    f"Application '{app_id}' is still '{status_text or 'Pending'}' after reassigning.{assignee_note}"
                )

            candidate_usernames = [uname for _role, uname in candidates]
            if (
                assignee_username
                and assignee_username.casefold() not in candidate_by_user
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
                        f"   [Warning] Managed delegation setup for '{assignee_username}' skipped: {exc}"
                    )

            try:
                self.login_as_role("approver")
                reassign_msg = self.reassign_application_to_user(app_id, candidate_usernames)
                reassigned_just_now = True
                # Jump straight to the reassigned target role on the next iteration
                for rkey, uname in candidates:
                    if f"({uname.casefold()})" in reassign_msg.casefold():
                        preferred_role = rkey
                        break
                continue
            except Exception as exc:
                raise BlockedTest(
                    f"Application '{app_id}' is still '{status_text or 'Pending'}' after exhausting "
                    f"configured approvers.{assignee_note} Reassignment to {candidate_usernames} failed: {exc}"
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

    # ------------------------------------------------------------------
    # Unclaimed Tasks Queue Flow (WF-TC192, WF-TC230..WF-TC233)
    # ------------------------------------------------------------------

    def ensure_temporary_unclaimed_assignments(
        self,
        process_name: str,
        initiator_username: str,
        assignee_usernames: Sequence[str],
    ) -> dict[str, object]:
        """Ensure `initiator_username` (start task) and `assignee_usernames` (assign_type=3 task) are assigned, with LIFO restore."""
        self.login_as_role("approver")
        self.open_inbox()  # ensures CSRF cookie & authenticated session on origin

        info = self.driver.execute_async_script(
            """
            var procName = (arguments[0] || '').trim().toLowerCase();
            var initUser = (arguments[1] || '').trim().toLowerCase();
            var assignees = (arguments[2] || []).map(function(u){ return String(u || '').trim().toLowerCase(); });
            var cb = arguments[arguments.length - 1];

            function get(u) {
                return new Promise(function(resolve, reject) {
                    jQuery.getJSON(u, resolve).fail(function(x){ reject('GET ' + u + ' -> HTTP ' + x.status); });
                });
            }
            function csrfToken() {
                var m = document.cookie.match(/(?:^|;\\s*)csrftoken=([^;]+)/);
                return m ? decodeURIComponent(m[1]) : '';
            }
            function patchTask(taskId, userIds) {
                return new Promise(function(resolve, reject) {
                    jQuery.ajax({
                        type: 'PATCH',
                        url: '/api/v1/workflow/task/' + taskId + '/',
                        contentType: 'application/json',
                        headers: {'X-CSRFToken': csrfToken()},
                        data: JSON.stringify({user: userIds}),
                        success: resolve,
                        error: function(x){ reject('PATCH task ' + taskId + ' -> HTTP ' + x.status + ': ' + (x.responseText || '')); }
                    });
                });
            }

            Promise.all([
                get('/api/v1/workflow/project/?limit=500'),
                get('/api/v1/user/?limit=1000')
            ]).then(function(pair) {
                var projs = Array.isArray(pair[0]) ? pair[0] : (pair[0].results || pair[0].data || []);
                var users = Array.isArray(pair[1]) ? pair[1] : (pair[1].results || pair[1].data || []);
                var userIdByName = {};
                users.forEach(function(u) {
                    if (u && u.username) userIdByName[String(u.username).trim().toLowerCase()] = u.id;
                });

                var proc = projs.find(function(p) {
                    return p && p.published && String(p.title || '').trim().toLowerCase() === procName;
                });
                if (!proc) {
                    cb({ok: false, error: 'Published process not found: ' + procName});
                    return;
                }

                var initId = userIdByName[initUser];
                var assigneeIds = assignees.map(function(u){ return userIdByName[u]; }).filter(Boolean);
                if (!initId) {
                    cb({ok: false, error: 'Initiator user ID not found for: ' + initUser});
                    return;
                }
                if (assigneeIds.length < assignees.length) {
                    cb({ok: false, error: 'Not all assignee usernames resolved to user IDs: ' + JSON.stringify(assignees)});
                    return;
                }

                get('/api/v1/workflow/task/?project_id=' + proc.id).then(function(tasks) {
                    var startTask = (tasks || []).find(function(t){ return Boolean(t.start); });
                    var unclaimedTask = (tasks || []).find(function(t){ return Number(t.assignment_type) === 3; });
                    if (!startTask || !unclaimedTask) {
                        cb({ok: false, error: 'Process "' + proc.title + '" does not have both a start task and a Self-Service (assignment_type=3) task.'});
                        return;
                    }

                    var patched = [];
                    var ops = [];

                    var origStartUsers = (startTask.user || []).slice();
                    if (origStartUsers.indexOf(initId) === -1) {
                        var nextStart = origStartUsers.concat([initId]);
                        patched.push({task_id: startTask.id, orig_users: origStartUsers});
                        ops.push(patchTask(startTask.id, nextStart));
                    }

                    var origUnclaimedUsers = (unclaimedTask.user || []).slice();
                    var nextUnclaimed = origUnclaimedUsers.slice();
                    var changedUnclaimed = false;
                    assigneeIds.forEach(function(uid) {
                        if (nextUnclaimed.indexOf(uid) === -1) {
                            nextUnclaimed.push(uid);
                            changedUnclaimed = true;
                        }
                    });
                    if (changedUnclaimed) {
                        patched.push({task_id: unclaimedTask.id, orig_users: origUnclaimedUsers});
                        ops.push(patchTask(unclaimedTask.id, nextUnclaimed));
                    }

                    Promise.all(ops).then(function() {
                        cb({
                            ok: true,
                            project_id: proc.id,
                            start_task_id: startTask.id,
                            unclaimed_task_id: unclaimedTask.id,
                            patched: patched
                        });
                    }).catch(function(err) {
                        cb({ok: false, error: String(err)});
                    });
                }).catch(function(err) {
                    cb({ok: false, error: String(err)});
                });
            }).catch(function(err) {
                cb({ok: false, error: String(err)});
            });
            """,
            process_name,
            initiator_username,
            list(assignee_usernames),
        )

        if not info or not info.get("ok"):
            raise SetupError(
                f"Could not prepare unclaimed task assignments for '{process_name}': "
                f"{(info or {}).get('error', 'unknown error')}"
            )

        patched = info.get("patched") or []
        if patched:
            def _restore_tasks() -> None:
                self.login_as_role("approver")
                self.cases.open_queue(cfg.BASE_URL, cfg.ROUTE_INBOX)
                res = self.driver.execute_async_script(
                    """
                    var patches = arguments[0] || [];
                    var cb = arguments[arguments.length - 1];
                    var m = document.cookie.match(/(?:^|;\\s*)csrftoken=([^;]+)/);
                    var token = m ? decodeURIComponent(m[1]) : '';
                    Promise.all(patches.map(function(item) {
                        return new Promise(function(resolve, reject) {
                            jQuery.ajax({
                                type: 'PATCH',
                                url: '/api/v1/workflow/task/' + item.task_id + '/',
                                contentType: 'application/json',
                                headers: {'X-CSRFToken': token},
                                data: JSON.stringify({user: item.orig_users}),
                                success: resolve,
                                error: function(x){ reject('HTTP ' + x.status); }
                            });
                        });
                    })).then(function(){ cb({ok: true}); }).catch(function(e){ cb({ok: false, error: String(e)}); });
                    """,
                    patched,
                )
                if not (res and res.get("ok")):
                    raise RuntimeError(f"Failed restoring task assignments: {(res or {}).get('error')}")

            self.register_cleanup(
                f"restore original task assignees for '{process_name}'",
                _restore_tasks,
            )

        return info

    def _find_case_in_unclaimed(self, app_id: str, retry_timeout: float = 4.0) -> bool:
        """Check current user's Unclaimed queue (/workflow/case/non_claimed) for `app_id`."""
        def _lookup() -> bool:
            self.open_unclaimed()
            if self.cases.find_row(app_id) is not None:
                return True
            if self.cases.row_count() > 0:
                try:
                    self.cases.search(app_id)
                except LookupError:
                    return False
                return self.cases.find_row(app_id) is not None
            return False

        if _lookup():
            return True
        if retry_timeout <= 0:
            return False

        deadline = time.monotonic() + retry_timeout
        while time.monotonic() < deadline:
            if _lookup():
                return True
        return False

    def resolve_unclaimed_assignee_roles(
        self,
        assignee_roles: Sequence[str] | None = None,
    ) -> list[tuple[str, str]]:
        """Resolve distinct assigned user roles expected to receive an unclaimed task notification."""
        if assignee_roles is not None:
            candidate_roles = list(assignee_roles)
        else:
            candidate_roles = []
            if cfg.env_str("WORKFLOW_PROFILE_UNCLAIMED_USER_1_USERNAME"):
                candidate_roles.append("unclaimed_user_1")
            else:
                candidate_roles.append("approver")

            if cfg.env_str("WORKFLOW_PROFILE_UNCLAIMED_USER_2_USERNAME"):
                candidate_roles.append("unclaimed_user_2")
            else:
                candidate_roles.extend(["unclaimed_user_2", "delegatee", "approver_2"])

            if cfg.env_str("WORKFLOW_PROFILE_UNCLAIMED_USER_3_USERNAME"):
                candidate_roles.append("unclaimed_user_3")

        resolved: list[tuple[str, str]] = []
        seen_users: set[str] = set()
        for role_key in candidate_roles:
            try:
                profile = cfg.get_profile(role_key)
            except cfg.WorkflowConfigError:
                continue
            uname_key = profile.username.strip().casefold()
            if uname_key in seen_users:
                continue
            seen_users.add(uname_key)
            resolved.append((role_key, profile.username))
            # If caller did not pass explicit roles and no 3rd unclaimed user is set, cap at 2 assignees
            if (
                assignee_roles is None
                and not cfg.env_str("WORKFLOW_PROFILE_UNCLAIMED_USER_3_USERNAME")
                and len(resolved) >= 2
            ):
                break
        return resolved

    def verify_unclaimed_queue_and_notifications(
        self,
        app_id: str,
        baseline: dict[str, object],
        assignee_roles: Sequence[str] | None = None,
        timeout: int = 25,
    ) -> tuple[list[tuple[str, str]], str]:
        """Verify `app_id` appears in Unclaimed queue and triggers system + email notifications for all assigned users."""
        assignees = self.resolve_unclaimed_assignee_roles(assignee_roles)
        if len(assignees) < 2:
            raise BlockedTest(
                "At least 2 distinct assigned users are required to verify unclaimed queue notifications. "
                "Set WORKFLOW_PROFILE_UNCLAIMED_USER_1_USERNAME/PASSWORD and "
                "WORKFLOW_PROFILE_UNCLAIMED_USER_2_USERNAME/PASSWORD in dms/.env."
            )

        sys_kw = data.build_notification_keywords("unclaimed", app_id, channel="system")
        mail_kw = data.build_notification_keywords("unclaimed", app_id, channel="email")
        min_epoch = float(baseline["epoch"]) if baseline and "epoch" in baseline else None
        actor = str((baseline or {}).get("actor") or "").strip().casefold()
        actor_notif_ids = (baseline or {}).get("notif_ids")

        email_watch = self.start_email_watch(mail_kw, min_email_epoch=min_epoch)
        per_user_alerts: list[tuple[str, str]] = []
        found_any_in_unclaimed = False

        try:
            for role_key, username in assignees:
                self.login_as_role(role_key)
                in_unclaimed = self._find_case_in_unclaimed(app_id, retry_timeout=4.0)
                if not in_unclaimed:
                    if not found_any_in_unclaimed and self._find_case_in_inbox(app_id):
                        raise BlockedTest(
                            f"Application '{app_id}' landed in '{username}' Inbox instead of Unclaimed queue. "
                            "Ensure WORKFLOW_PROCESS_UNCLAIMED in dms/.env points to a published process "
                            "whose next task uses Self-Service (Unclaimed) assignment."
                        )
                    raise AssertionError(
                        f"Expected application '{app_id}' in Unclaimed queue (/workflow/case/non_claimed) "
                        f"for assigned user '{username}', but it was not found."
                    )
                found_any_in_unclaimed = True

                ignore_ids = (
                    actor_notif_ids
                    if isinstance(actor_notif_ids, set) and actor == username.strip().casefold()
                    else None
                )
                with self.step(f"Verify system notification for '{username}' ({sys_kw})"):
                    sys_msg = self.notifications.wait_for_notification(
                        sys_kw,
                        timeout=timeout,
                        ignore_ids=ignore_ids,
                    )
                per_user_alerts.append((username, sys_msg))

            email_note = "Email check skipped (email not configured)."
            if email_watch is not None:
                with self.step(
                    f"Verify email notification for {email_watch.keywords} (wait up to {email_watch.timeout}s)"
                ):
                    ok_mail, mail_msg = email_watch.future.result(timeout=email_watch.timeout + 35)
                    if not ok_mail:
                        raise AssertionError(mail_msg)
                    email_note = mail_msg
            elif cfg.require_email_check():
                raise BlockedTest(
                    "Configure WORKFLOW_EMAIL_BACKEND=outlook (with WORKFLOW_OUTLOOK_ACCOUNT) "
                    "or WORKFLOW_IMAP_* in dms/.env to verify email delivery."
                )
            return per_user_alerts, email_note
        finally:
            if email_watch is not None:
                email_watch.close()
                if email_watch in self._active_email_watches:
                    self._active_email_watches.remove(email_watch)

    # ------------------------------------------------------------------
    # Overdue Application Notification Flow (WF-TC193, WF-TC227..WF-TC229)
    # ------------------------------------------------------------------

    def _find_case_in_overdue(self, app_id: str, retry_timeout: float = 0.0) -> bool:
        """Check current user's Overdue queue (/workflow/case/overdue/) for `app_id`."""
        def _lookup() -> bool:
            self.open_overdue()
            if self.cases.find_row(app_id) is not None:
                return True
            if self.cases.row_count() > 0:
                try:
                    self.cases.search(app_id)
                except LookupError:
                    return False
                return self.cases.find_row(app_id) is not None
            return False

        if _lookup():
            return True
        if retry_timeout <= 0:
            return False

        deadline = time.monotonic() + retry_timeout
        while time.monotonic() < deadline:
            time.sleep(min(5.0, max(0.5, deadline - time.monotonic())))
            if _lookup():
                return True
        return False

    def inspect_process_overdue_config(self, process_name: str) -> dict[str, object]:
        """Inspect whether `process_name` has `reminder_notification` or any `sla_event_rule` configured."""
        if not process_name:
            return {}
        try:
            res = self.driver.execute_async_script(
                r"""
                var procName = (arguments[0] || '').trim().toLowerCase();
                var cb = arguments[arguments.length - 1];
                function get(u) {
                    return new Promise(function(resolve) {
                        if (!window.jQuery) { resolve(null); return; }
                        jQuery.getJSON(u, resolve).fail(function(){ resolve(null); });
                    });
                }
                get('/api/v1/workflow/project/?limit=500').then(function(projs) {
                    var arr = Array.isArray(projs) ? projs : ((projs && (projs.results || projs.data)) || []);
                    var proc = arr.find(function(p) {
                        return p && p.published && String(p.title || '').trim().toLowerCase() === procName;
                    });
                    if (!proc) { cb({}); return; }
                    get('/api/v1/workflow/task/?project_id=' + proc.id).then(function(tasks) {
                        var nonStart = (tasks || []).filter(function(t){ return !t.start; });
                        Promise.all(nonStart.map(function(t) {
                            var url = '/api/v1/workflow/sla_event_rule/?project=' + proc.id
                                + '&process=' + encodeURIComponent(t.process || 'Process_1')
                                + '&task=' + encodeURIComponent(t.element_id || '')
                                + '&draw=1&start=0&length=10';
                            return get(url).then(function(d){ return (d && d.recordsTotal) ? Number(d.recordsTotal) : 0; });
                        })).then(function(counts) {
                            var totalRules = counts.reduce(function(a, b){ return a + b; }, 0);
                            var minDurationHours = nonStart.reduce(function(m, t) {
                                var v = Number(t.duration || 0);
                                return v > 0 ? Math.min(m, v) : m;
                            }, 9999);
                            cb({
                                project_id: proc.id,
                                reminder_notification: Boolean(proc.reminder_notification),
                                sla_event_rule_count: totalRules,
                                min_duration_hours: minDurationHours < 9999 ? minDurationHours : null
                            });
                        });
                    });
                }).catch(function(){ cb({}); });
                """,
                process_name,
            )
            return res if isinstance(res, dict) else {}
        except Exception:
            return {}

    def prepare_overdue_application(
        self,
        process_key: str = "overdue",
        app_id: str = "",
        wait_seconds: int = 0,
        role_key: str = "overdue_user",
        tag: str = "WF193",
    ) -> dict[str, object]:
        """Locate an overdue application in /workflow/case/overdue/ (or initiate and wait if `wait_seconds > 0`)."""
        configured_process = data.get_process_name(process_key).strip()
        target_app_id = (app_id or cfg.OVERDUE_APP_ID).strip()

        if wait_seconds > 0:
            if not configured_process:
                raise BlockedTest(
                    "Set WORKFLOW_PROCESS_OVERDUE (or WORKFLOW_PROCESS_DEFAULT) in dms/.env "
                    "to initiate and wait for an overdue application."
                )
            self.login_as_role("initiator")
            baseline = self.snapshot_alert_baseline()
            initiated = self.initiate_application(
                process_name=configured_process,
                tag=data.unique_tag(tag),
            )
            new_app_id = initiated["app_id"]
            if not new_app_id:
                raise SetupError("Could not extract App ID after initiating overdue test application.")

            concerned_user = self.login_as_role(role_key)
            with self.step(
                f"Wait up to {wait_seconds}s for application '{new_app_id}' to appear in Overdue queue"
            ):
                if not self._find_case_in_overdue(new_app_id, retry_timeout=float(wait_seconds)):
                    raise BlockedTest(
                        f"Application '{new_app_id}' did not enter /workflow/case/overdue/ within {wait_seconds}s. "
                        "Note: Robo2mation task SLA duration is configured in hours (minimum 1 hour); "
                        "omit WORKFLOW_OVERDUE_WAIT_SECONDS to verify an existing overdue application."
                    )
            return {
                "app_id": new_app_id,
                "process_name": configured_process,
                "concerned_user": concerned_user,
                "min_email_epoch": float(baseline["epoch"]),
                "baseline": baseline,
            }

        concerned_user = self.login_as_role(role_key)
        self.open_overdue()
        row = None
        matched_hist_app_id = ""
        if target_app_id:
            if not self._find_case_in_overdue(target_app_id):
                raise BlockedTest(
                    f"Configured WORKFLOW_OVERDUE_APP_ID='{target_app_id}' was not found in "
                    f"'{concerned_user}' Overdue queue (/workflow/case/overdue/)."
                )
            row = self.cases.find_row(target_app_id)
        else:
            # Prefer an Overdue application that actually has an overdue/SLA notification in recent history
            visible_rows = self.cases.get_visible_rows()[:100]
            candidate_ids = []
            for rdict in visible_rows:
                cell = next((v for k, v in rdict.items() if "app id" in k.casefold()), "")
                aid = CaseFormPage.parse_app_id_from_text(cell) or (cell.split()[0] if cell.strip() else "")
                if aid and aid not in candidate_ids:
                    candidate_ids.append(aid)
            if candidate_ids:
                hist_hit = self.notifications.find_matching_app_id_in_history(
                    candidate_ids,
                    any_keywords=data.OVERDUE_NOTIFICATION_MARKERS,
                    max_pages=25,
                )
                if hist_hit:
                    matched_hist_app_id = hist_hit[0]
                    row = self.cases.find_row(matched_hist_app_id)
            if row is None and configured_process:
                row = self.cases.find_row(configured_process)
            if row is None and self.cases.row_count() > 0:
                row = self.cases.find_first_row()

        if row is None:
            raise BlockedTest(
                f"No overdue applications found in '{concerned_user}' Overdue queue (/workflow/case/overdue/). "
                "Wait for an active task SLA to expire or set WORKFLOW_OVERDUE_APP_ID / WORKFLOW_OVERDUE_WAIT_SECONDS in dms/.env."
            )

        resolved_app_id = (
            target_app_id
            or matched_hist_app_id
            or CaseFormPage.parse_app_id_from_text(row.text)
            or row.text.split()[0]
        )
        # Extract process name from row if available
        row_cells = [td.text.strip() for td in row.find_elements("tag name", "td") if td.text.strip()]
        resolved_process = configured_process
        if not resolved_process and len(row_cells) >= 2:
            resolved_process = row_cells[1]
        elif configured_process and configured_process.casefold() not in row.text.casefold() and len(row_cells) >= 2:
            resolved_process = row_cells[1]

        return {
            "app_id": resolved_app_id,
            "process_name": resolved_process,
            "concerned_user": concerned_user,
            "min_email_epoch": None,
            "baseline": None,
        }

    def verify_overdue_notification(
        self,
        app_id: str,
        process_name: str = "",
        min_email_epoch: float | None = None,
        baseline: dict[str, object] | None = None,
        system_timeout: int = 12,
    ) -> str:
        """Verify overdue/SLA system notification (bell + history) and email notification for `app_id`."""
        markers = data.OVERDUE_NOTIFICATION_MARKERS
        # Existing overdue cases should already have emails in mailbox, so avoid waiting 90s when min_email_epoch is None
        mail_wait = cfg.EMAIL_WAIT_TIMEOUT if min_email_epoch is not None else min(cfg.EMAIL_WAIT_TIMEOUT, 15)
        email_watch = self.start_email_watch(
            [app_id],
            email_timeout=mail_wait,
            min_email_epoch=min_email_epoch,
            any_keywords=markers,
        )

        ignore_ids = None
        if baseline:
            actor = str(baseline.get("actor") or "").strip().casefold()
            raw_ids = baseline.get("notif_ids")
            if actor and actor == self.current_username.strip().casefold() and isinstance(raw_ids, set):
                ignore_ids = raw_ids

        def _diagnose_or_fail(reason: str) -> None:
            proc_cfg = self.inspect_process_overdue_config(process_name)
            sla_cnt = proc_cfg.get("sla_event_rule_count")
            rem_on = proc_cfg.get("reminder_notification")
            if proc_cfg and (sla_cnt == 0 or rem_on is False):
                raise BlockedTest(
                    f"Application '{app_id}' is Overdue in /workflow/case/overdue/, but process "
                    f"'{process_name}' has sla_event_rule_count={sla_cnt}, reminder_notification={rem_on}, "
                    "so the server does not emit overdue notifications for it. Add an SLA Event rule "
                    f"(e.g., 101% Duration, Notify Task User) on the process or set WORKFLOW_OVERDUE_APP_ID in .env. ({reason})"
                )
            diag = f" [process='{process_name}', cfg={proc_cfg}]" if proc_cfg else f" [process='{process_name}']"
            raise AssertionError(f"{reason}{diag}")

        try:
            sys_msg = ""
            try:
                with self.step(
                    f"Verify overdue system notification for '{app_id}' (markers: {list(markers)})"
                ):
                    sys_msg = self.notifications.wait_for_notification_with_markers(
                        required_keywords=[app_id],
                        any_keywords=markers,
                        timeout=system_timeout,
                        ignore_ids=ignore_ids,
                        check_history_pages=25,
                    )
            except AssertionError as sys_exc:
                _diagnose_or_fail(str(sys_exc))

            email_note = "Email check skipped (email not configured)."
            if email_watch is not None:
                with self.step(
                    f"Verify overdue email notification for '{app_id}' (wait up to {email_watch.timeout}s)"
                ):
                    ok_mail, mail_msg = email_watch.future.result(timeout=email_watch.timeout + 35)
                    if not ok_mail:
                        _diagnose_or_fail(mail_msg)
                    email_note = mail_msg
            elif cfg.require_email_check():
                raise BlockedTest(
                    "Configure WORKFLOW_EMAIL_BACKEND=outlook (with WORKFLOW_OUTLOOK_ACCOUNT) "
                    "or WORKFLOW_IMAP_* in dms/.env to verify email delivery."
                )

            return f"Overdue system notification verified ('{sys_msg}'). {email_note}"
        finally:
            if email_watch is not None:
                email_watch.close()
                if email_watch in self._active_email_watches:
                    self._active_email_watches.remove(email_watch)

    # ------------------------------------------------------------------
    # Output Document Generation Flow (WF-TC194, WF-TC211)
    # ------------------------------------------------------------------

    def get_configured_output_document_names(self, process_name: str) -> list[str]:
        """Return configured Output Document titles/generated names for `process_name`, or empty list."""
        if not process_name:
            return []
        try:
            names = self.driver.execute_async_script(
                r"""
                var procName = (arguments[0] || '').trim().toLowerCase();
                var cb = arguments[arguments.length - 1];
                function get(u) {
                    return new Promise(function(resolve) {
                        if (!window.jQuery) { resolve([]); return; }
                        jQuery.getJSON(u, resolve).fail(function(){ resolve([]); });
                    });
                }
                get('/api/v1/workflow/project/?limit=500').then(function(projs) {
                    var arr = Array.isArray(projs) ? projs : ((projs && (projs.results || projs.data)) || []);
                    var proc = arr.find(function(p) {
                        return p && p.published && String(p.title || '').trim().toLowerCase() === procName;
                    });
                    if (!proc) { cb([]); return; }
                    get('/api/v1/workflow/output_document/?project=' + proc.id).then(function(docs) {
                        var out = [];
                        (docs || []).forEach(function(d) {
                            var label = String((d && (d.generated_name || d.title)) || '').trim();
                            if (label) out.push(label);
                        });
                        cb(out);
                    });
                }).catch(function(){ cb([]); });
                """,
                process_name,
            )
            return [str(n) for n in (names or []) if n]
        except Exception:
            return []

    def open_participated_summary(self, app_id: str) -> None:
        """Open Application Summary for `app_id` from My Participated."""
        self.open_participated()
        if self.cases.find_row(app_id) is None and self.cases.row_count() > 0:
            try:
                self.cases.search(app_id)
            except LookupError:
                pass
        if self.cases.find_row(app_id) is None:
            raise SetupError(f"Application '{app_id}' was not found in My Participated.")
        with self.step(f"Open Application Summary for '{app_id}'"):
            self.cases.open_summary(app_id, via="app_id")
            self.summary.assert_summary_loaded(app_id=app_id)

    def verify_output_document_generation(
        self,
        process_key: str = "output_doc",
        tag: str = "WF194",
    ) -> dict[str, object]:
        """Initiate (and approve if needed) an application and verify generated output document + template integrity."""
        process_name = data.get_process_name(process_key).strip()
        if not process_name:
            raise BlockedTest(
                "Configure WORKFLOW_PROCESS_OUTPUT_DOC (or WORKFLOW_PROCESS_DEFAULT) in dms/.env "
                "with a published process that has an Output Document assigned."
            )

        initiator = self.login_as_role("initiator")
        expected_templates = self.get_configured_output_document_names(process_name)
        if not expected_templates:
            try:
                expected_templates = self.as_role(
                    "approver", lambda: self.get_configured_output_document_names(process_name)
                )
            except Exception:
                expected_templates = []

        initiated = self.initiate_application(
            process_name=process_name,
            tag=data.unique_tag(tag),
        )
        app_id = initiated["app_id"]
        if not app_id:
            raise SetupError("Could not extract App ID after initiating application.")

        self.open_participated_summary(app_id)
        entries = self.summary.get_generated_document_entries()
        approval_steps: list[tuple[str, str]] = []

        if not entries:
            approver = self.login_as_role("approver")
            if self._find_case_in_inbox(app_id, retry_timeout=4.0):
                self._open_case_for_approval(app_id)
                approve_msg = self.approve_open_case(app_id, tag=tag)
                approval_steps.append((approver, approve_msg))

            self.login_as_role("initiator")
            self.open_participated_summary(app_id)
            entries = self.summary.get_generated_document_entries()

        if not entries:
            extra_approvals, _ = self.complete_application_by_approvers(app_id, tag=tag)
            approval_steps.extend(extra_approvals)
            self.login_as_role("initiator")
            self.open_participated_summary(app_id)
            entries = self.summary.get_generated_document_entries()

        if not entries:
            if not expected_templates:
                raise BlockedTest(
                    f"Process '{process_name}' has no Output Document assigned and generated no documents "
                    f"for App ID '{app_id}'. Set WORKFLOW_PROCESS_OUTPUT_DOC in dms/.env."
                )
            raise AssertionError(
                f"Expected generated output document(s) {expected_templates} for App ID '{app_id}', "
                "but the Generated Documents tab is empty."
            )

        generated_names = [e["name"] for e in entries]
        if expected_templates:
            missing_templates = [
                exp for exp in expected_templates
                if not any(exp.casefold() in name.casefold() for name in generated_names)
            ]
            if missing_templates:
                raise AssertionError(
                    f"Generated documents {generated_names} for App ID '{app_id}' did not include "
                    f"configured template(s) {missing_templates} (expected all of {expected_templates})."
                )

        with self.step(f"Open & validate generated output document '{entries[0]['name']}'"):
            opened = self.summary.open_generated_document(index=0)
            if not opened.get("opened_tab"):
                raise AssertionError(
                    f"Clicking generated output document '{entries[0]['name']}' did not open in a new tab."
                )
            if not opened.get("http_ok") or int(opened.get("size_bytes") or 0) <= 0:
                raise AssertionError(
                    f"Generated output document '{entries[0]['name']}' failed payload validation: "
                    f"HTTP {opened.get('http_status')}, size={opened.get('size_bytes')} bytes."
                )
            href_low = str(opened.get("href") or "").lower()
            if href_low.endswith(".pdf") and not str(opened.get("header") or "").startswith("%PDF"):
                raise AssertionError(
                    f"Generated PDF '{entries[0]['name']}' does not have a valid %PDF header "
                    f"(got {opened.get('header')!r})."
                )

        return {
            "initiator": initiator,
            "process_name": process_name,
            "app_id": app_id,
            "init_message": initiated["message"],
            "approval_steps": approval_steps,
            "expected_templates": expected_templates,
            "entries": entries,
            "opened": opened,
        }

    # ------------------------------------------------------------------
    # Inbox Operations Flow (WF-TC195..WF-TC207)
    # ------------------------------------------------------------------

    def ensure_inbox_case(self, process_key: str = "default", tag: str = "WF") -> str:
        """Return an App ID present in the current user's Inbox, initiating one only if Inbox is empty."""
        self.open_inbox()
        process_name = data.get_process_name(process_key).strip()
        row = self.cases.find_row(process_name) if process_name else None
        if row is None and self.cases.row_count() > 0:
            row = self.cases.find_first_row()

        if row is not None:
            app_id = CaseFormPage.parse_app_id_from_text(row.text) or row.text.split()[0]
            if app_id:
                return app_id

        initiated = self.as_role(
            "initiator",
            lambda: self.initiate_application(
                process_key=process_key,
                tag=data.unique_tag(tag),
            ),
        )
        app_id = initiated["app_id"]
        if not app_id or not self._find_case_in_inbox(app_id, retry_timeout=4.0):
            raise SetupError(
                f"Could not locate an application in '{self.current_username}' Inbox."
            )
        return app_id

    def open_and_verify_inbox_application(self, app_id: str, via: str = "double_click") -> str:
        """Open `app_id` from Inbox strictly via `'double_click'` or `'button'` and assert the eForm opened."""
        self.open_inbox()
        with self.step(f"Open application '{app_id}' from Inbox (via {via})"):
            self.cases.open_application(app_id, via=via)
            return self.form.assert_application_opened(expected_app_id=app_id)

    def open_and_verify_inbox_summary(self, app_id: str, via: str = "app_id") -> str:
        """Open Application Summary for `app_id` from Inbox strictly via `'app_id'` link or `'button'`."""
        self.open_inbox()
        with self.step(f"Open Application Summary for '{app_id}' from Inbox (via {via})"):
            self.cases.open_summary(app_id, via=via)
            self.summary.assert_summary_loaded(app_id=app_id)
            info_text = self.summary.get_general_information()
            if not info_text.strip():
                raise AssertionError(f"Application Summary for '{app_id}' shows no application details.")
            return info_text

    def verify_inbox_eform_reuse(self, app_id: str) -> dict[str, object]:
        """Reuse the eForm of Inbox `app_id` and verify a new form opens prefilled with all source data."""
        with self.step(f"Read eForm data of source application '{app_id}'"):
            self.open_and_verify_inbox_application(app_id, via="double_click")
            source_values = {k: v for k, v in self.form.read_eform_field_values().items() if v}
            if not source_values:
                raise SetupError(f"Application '{app_id}' has no filled eForm fields to reuse.")

        self.open_inbox()
        with self.step(f"Click 'eForm Reuse' for application '{app_id}'"):
            self.cases.click_eform_reuse(app_id)
            reused_app_id = self.form.assert_application_opened()
            if reused_app_id and reused_app_id.strip().casefold() == app_id.strip().casefold():
                raise AssertionError(
                    f"'eForm Reuse' reopened existing App ID '{app_id}' instead of creating a new application."
                )
            reused_all = self.form.read_eform_field_values()
            reused_values = {k: v for k, v in reused_all.items() if v}

        with self.step("Verify the reused eForm is filled with all source application data"):
            if not reused_values:
                raise AssertionError("'eForm Reuse' opened a form, but no fields were filled in.")
            common_keys = [k for k in source_values if k in reused_all]
            matched = sorted(k for k in common_keys if reused_all.get(k) == source_values[k])
            mismatched = {
                k: {"source": source_values[k], "reused": reused_all.get(k, "")}
                for k in source_values
                if reused_all.get(k) != source_values[k]
            }
            if not matched:
                raise AssertionError(
                    f"Reused eForm does not carry any data from application '{app_id}'. "
                    f"Source fields: {sorted(source_values)}; reused fields: {sorted(reused_values)}."
                )
            if mismatched and len(matched) < len(source_values):
                # Allow extra read-only/approver-only fields not present on Initiator form,
                # but fail if ANY field present on the reused Initiator form became blank or altered.
                present_mismatches = {k: v for k, v in mismatched.items() if k in reused_all}
                if present_mismatches:
                    raise AssertionError(
                        f"Reused eForm values did not match source application '{app_id}': {present_mismatches}"
                    )
        return {
            "app_id": app_id,
            "reused_app_id": reused_app_id,
            "filled": len(reused_values),
            "matched": matched,
        }

    def submit_and_verify_inbox_application(
        self,
        process_key: str = "default",
        tag: str = "WF196",
    ) -> dict[str, str]:
        """Open a fresh Inbox case via double-click, click Submit/Approve, and verify confirmation + next-task routing."""
        approver = self.login_as_role("approver")
        app_id, _ = self.open_inbox_case_for_action(
            "approve",
            process_key=process_key,
            fresh=True,
            tag=tag,
        )
        approve_msg = self.approve_open_case(app_id, tag=tag)
        next_user = self._parse_next_user_from_message(approve_msg)
        next_task_match = re.search(r"Next\s+Task\s*:\s*([^\n]+)", approve_msg, re.I)
        next_task_text = next_task_match.group(1).strip() if next_task_match else ""
        is_completed = any(w in approve_msg.casefold() for w in ("complet", "finish"))

        self.open_inbox()
        if is_completed or (
            next_user and next_user.casefold() != self.current_username.strip().casefold()
        ):
            with self.step(
                f"Verify application '{app_id}' moved out of '{self.current_username}' Inbox"
            ):
                self.cases.assert_app_not_visible(app_id, timeout=10, search_first=True)
        elif not next_task_match:
            raise AssertionError(
                f"Expected routing or completion confirmation after approving '{app_id}', "
                f"got: '{approve_msg}'"
            )

        # Verify application actually arrived in the next user's Inbox (or Participated summary reflects next task)
        if not is_completed and next_user:
            matched_role = None
            for rkey in ("approver_2", "approver_3", "initiator", "delegatee", "approver"):
                try:
                    prof = cfg.get_profile(rkey)
                except cfg.WorkflowConfigError:
                    continue
                if prof.username.strip().casefold() == next_user.casefold():
                    matched_role = rkey
                    break
            if matched_role is not None:
                with self.step(f"Verify application '{app_id}' arrived in next user '{next_user}' Inbox"):
                    found_next = self.as_role(
                        matched_role,
                        lambda: self._find_case_in_inbox(app_id, retry_timeout=5.0),
                    )
                    if not found_next:
                        raise AssertionError(
                            f"Application '{app_id}' did not arrive in next user '{next_user}' Inbox."
                        )
            else:
                with self.step(f"Verify application '{app_id}' summary reflects next user '{next_user}'"):
                    status_text, cur_task_user = self._inspect_application_status(app_id)
                    if cur_task_user and next_user.casefold() not in cur_task_user.casefold():
                        raise AssertionError(
                            f"Expected Current Task User '{next_user}' on App ID '{app_id}', "
                            f"got '{cur_task_user}' (status='{status_text}')."
                        )

        return {
            "approver": approver,
            "app_id": app_id,
            "message": approve_msg,
            "next_task": next_task_text,
            "next_user": next_user,
        }

    def verify_queue_search_fields(
        self,
        queue_key: str = "inbox",
        columns: Sequence[str] | None = None,
        ensure_row_fn: Callable[[], None] | None = None,
    ) -> dict[str, object]:
        """Data-driven search verification across every configured searchable column of `queue_key` + negative 0-row control."""
        qkey = queue_key.strip().lower()
        route = data.QUEUE_ROUTES.get(qkey)
        if not route:
            raise ValueError(f"Unknown workflow queue '{queue_key}'.")
        target_columns = tuple(columns) if columns is not None else data.QUEUE_SEARCH_COLUMNS.get(qkey, ())
        if not target_columns:
            raise ValueError(f"No search columns configured for queue '{queue_key}'.")

        label = qkey.replace("_", " ").title()
        self.ensure_on_queue(route, label)
        if self.cases.row_count() == 0 and ensure_row_fn is not None:
            ensure_row_fn()
            self.open_queue(route, label)

        total_rows = self.cases.assert_has_rows(qkey)
        discovered = self.cases.discover_row_values(target_columns)
        missing = [col for col in target_columns if not discovered.get(col)]
        if missing:
            raise SetupError(
                f"Could not discover sample values for column(s) {missing} on {label} queue."
            )

        strict_cols = {"app id", "process name", "query"}
        results: list[tuple[str, str, int]] = []
        for col in target_columns:
            term = self.cases.normalize_search_term(col, discovered[col])
            strict = self.cases.normalize(col) in strict_cols
            with self.step(f"Search {qkey} by {col} = '{term}'"):
                self.cases.search(term)
                try:
                    matched = self.cases.assert_search_results_match_column(col, term, strict_column=strict)
                except AssertionError:
                    # Retry once after clearing search in case a row changed or DataTable lagged
                    self.cases.clear_search()
                    refreshed = self.cases.discover_row_values((col,))
                    term = self.cases.normalize_search_term(col, refreshed.get(col) or discovered[col])
                    self.cases.search(term)
                    matched = self.cases.assert_search_results_match_column(col, term, strict_column=strict)
                results.append((col, term, matched))

        with self.step(f"Verify negative search returns 0 rows on {qkey} queue"):
            self.cases.assert_search_returns_zero("WF_NO_SUCH_RECORD_999999")

        # Clean up search state for subsequent tests without letting extra cleanup override passing sheet searches
        with self.step(f"Reset search state on {qkey} queue"):
            self.cases.clear_search()
            if self.cases.row_count() < 1:
                self.open_queue(route, label)

        return {
            "queue": qkey,
            "total_rows": total_rows,
            "searches": results,
        }

    def _prove_filter_exclusion(
        self,
        label_candidates: Sequence[str],
        apply_fn: Callable[[str], str],
        column_name: str,
        matched_value: str,
    ) -> str:
        """Select a second dropdown option != `matched_value` to prove the filter actually excludes non-matching rows."""
        options = self.cases.list_filter_options(label_candidates)
        wanted_low = matched_value.strip().casefold()
        alt = next(
            (opt for opt in options if opt.strip() and wanted_low not in opt.casefold() and opt.casefold() not in wanted_low),
            "",
        )
        if not alt:
            return ""
        with self.step(f"Exclusion check: filter by alternative option '{alt}'"):
            apply_fn(alt)
            rows = self.cases.get_visible_rows()
            if rows:
                # Verify none of the visible rows still belong to `matched_value`
                key = next(
                    (h for h in rows[0].keys() if self.cases.normalize(column_name) in self.cases.normalize(h)),
                    None,
                )
                if key is not None:
                    leaked = [r[key] for r in rows if wanted_low in r[key].casefold()]
                    if leaked:
                        raise AssertionError(
                            f"Filter exclusion failed: after selecting '{alt}', rows still showed '{matched_value}' ({leaked[:3]})."
                        )
        return alt

    def verify_queue_process_filter(
        self,
        queue_key: str = "inbox",
        ensure_row_fn: Callable[[], None] | None = None,
    ) -> dict[str, object]:
        """Select a process in the `queue_key` filter and verify only that process' applications are shown."""
        qkey = queue_key.strip().lower()
        route = data.QUEUE_ROUTES.get(qkey)
        if not route:
            raise ValueError(f"Unknown workflow queue '{queue_key}'.")
        if "Process" not in data.QUEUE_FILTER_TYPES.get(qkey, ()):
            raise ValueError(f"Queue '{queue_key}' has no Process filter configured.")

        label = qkey.replace("_", " ").title()
        self.ensure_on_queue(route, label)
        if self.cases.row_count() == 0 and ensure_row_fn is not None:
            ensure_row_fn()
            self.open_queue(route, label)

        self.cases.reset_filters()
        total_rows = self.cases.assert_has_rows(qkey)
        _filt_before, dt_total = self.cases.datatable_counts()
        process_name = self.cases.discover_row_values(("Process Name",)).get("Process Name", "")
        if not process_name:
            raise SetupError(f"Could not discover a Process Name on {label} queue.")

        with self.step(f"Filter {qkey} by Process = '{process_name}'"):
            chosen = self.cases.filter_by_process(process_name)
            shown_rows = self.cases.assert_all_rows_match_column("Process Name", process_name)
            dt_filtered, _ = self.cases.datatable_counts()

        effective_total = max(total_rows, dt_total)
        effective_shown = dt_filtered if dt_filtered > 0 else shown_rows
        exclusion_alt = ""
        if effective_shown >= effective_total:
            exclusion_alt = self._prove_filter_exclusion(
                ("Process", "Process Name"),
                self.cases.filter_by_process,
                "Process Name",
                chosen or process_name,
            )

        # Reset process filter cleanly so subsequent tests start unfiltered
        self.cases.reset_filters()

        return {
            "queue": qkey,
            "process": chosen or process_name,
            "total_rows": effective_total,
            "shown_rows": effective_shown,
            "exclusion_verified_with": exclusion_alt,
        }

    def set_inbox_priority(self, app_id: str, mark: bool = True) -> dict[str, object]:
        """Mark (or unmark) Inbox `app_id` as priority and verify the state persists after reload."""
        state = "priority" if mark else "normal"
        if not self._find_case_in_inbox(app_id, retry_timeout=4.0):
            raise SetupError(f"Application '{app_id}' was not found in '{self.current_username}' Inbox.")

        # Start from the opposite state so the test really changes the priority.
        if self.cases.is_row_priority(app_id) == mark:
            with self.step(f"Reset '{app_id}' to {'normal' if mark else 'priority'} before the test"):
                self.cases.toggle_priority(app_id, mark=not mark)
                if not self._find_case_in_inbox(app_id, retry_timeout=4.0):
                    raise SetupError(f"Application '{app_id}' disappeared from Inbox after resetting priority.")

        with self.step(f"{'Mark' if mark else 'Unmark'} application '{app_id}' as priority"):
            ok, message = self.cases.toggle_priority(app_id, mark=mark)
            if not ok:
                raise AssertionError(f"Setting '{app_id}' as {state} failed: '{message}'")

        with self.step(f"Verify application '{app_id}' is {state} after reload"):
            if not self._find_case_in_inbox(app_id, retry_timeout=4.0):
                raise AssertionError(f"Application '{app_id}' was not found in Inbox after setting {state}.")
            if self.cases.is_row_priority(app_id) != mark:
                raise AssertionError(f"Application '{app_id}' is not shown as {state} after reload.")
            if not mark:
                self.cases.filter_by_priority(True)
                self.cases.assert_app_not_visible(app_id, timeout=5, search_first=True)
                self.cases.filter_by_priority(False)

        return {"app_id": app_id, "state": state, "message": message}

    def verify_queue_priority_filter(
        self,
        queue_key: str = "inbox",
        ensure_priority_fn: Callable[[], None] | None = None,
    ) -> dict[str, object]:
        """Turn on the Priority filter of `queue_key` and verify only priority applications are shown."""
        qkey = queue_key.strip().lower()
        route = data.QUEUE_ROUTES.get(qkey)
        if not route:
            raise ValueError(f"Unknown workflow queue '{queue_key}'.")
        if "Priority" not in data.QUEUE_FILTER_TYPES.get(qkey, ()):
            raise ValueError(f"Queue '{queue_key}' has no Priority filter configured.")

        label = qkey.replace("_", " ").title()
        self.open_queue(route, label)
        if self.cases.priority_row_count() == 0 and ensure_priority_fn is not None:
            ensure_priority_fn()
            self.open_queue(route, label)

        total_rows = self.cases.assert_has_rows(qkey)
        if self.cases.priority_row_count() == 0:
            raise SetupError(f"No priority application is available in {label} queue to filter.")

        with self.step(f"Turn on Priority filter in {qkey} queue"):
            self.cases.filter_by_priority(True)
            shown_rows = self.cases.assert_all_rows_priority()

        with self.step(f"Turn off Priority filter in {qkey} queue"):
            self.cases.filter_by_priority(False)
            if self.cases.row_count() < shown_rows:
                raise AssertionError(f"Expected rows to restore after turning off Priority filter on {label} queue.")

        return {"queue": qkey, "total_rows": total_rows, "shown_rows": shown_rows}

    def set_inbox_reminder(self, app_id: str, reminder_datetime: str | None = None) -> dict[str, object]:
        """Set a reminder on Inbox `app_id` and verify it is saved (application appears under the Reminder filter)."""
        when = reminder_datetime or data.future_reminder_datetime()
        if not self._find_case_in_inbox(app_id, retry_timeout=4.0):
            raise SetupError(f"Application '{app_id}' was not found in '{self.current_username}' Inbox.")

        with self.step(f"Set reminder '{when}' for application '{app_id}'"):
            ok, message = self.cases.set_reminder(app_id, when)
            if not ok:
                raise AssertionError(f"Setting reminder for '{app_id}' failed: '{message}'")

        with self.step(f"Verify application '{app_id}' is shown under the Reminder filter"):
            self.open_inbox()
            self.cases.filter_by_reminder(True)
            if self.cases.find_row(app_id) is None:
                self.cases.search(app_id)
            if self.cases.find_row(app_id) is None:
                raise AssertionError(f"Application '{app_id}' is not listed under the Reminder filter after saving.")
            self.cases.filter_by_reminder(False)

        return {"app_id": app_id, "reminder": when, "message": message}

    @staticmethod
    def _choose_distinct_reminder_datetime(before_text: str, minutes_ahead: int = 60) -> str:
        """Pick a future reminder datetime whose clock minute does not collide with `before_text`."""
        from datetime import datetime, timedelta

        low_before = (before_text or "").casefold()
        for offset in (minutes_ahead, minutes_ahead + 65, minutes_ahead + 135):
            dt = datetime.now() + timedelta(minutes=offset)
            formatted = dt.strftime("%Y-%m-%d %H:%M")
            h12 = dt.strftime("%I:%M").lstrip("0").casefold()
            h24 = dt.strftime("%H:%M").casefold()
            if not low_before or (h12 not in low_before and h24 not in low_before):
                return formatted
        return data.future_reminder_datetime(minutes_ahead + 190)

    def update_inbox_reminder(self, app_id: str) -> dict[str, object]:
        """Change the existing reminder of Inbox `app_id` and verify the reminder is saved with the new time."""
        if not self._find_case_in_inbox(app_id, retry_timeout=4.0):
            raise SetupError(f"Application '{app_id}' was not found in '{self.current_username}' Inbox.")

        # Start from an application that already has a reminder.
        has_reminder, before = self.cases.read_reminder_state(app_id)
        if not has_reminder:
            with self.step(f"Set an initial reminder for '{app_id}'"):
                self.set_inbox_reminder(app_id, data.future_reminder_datetime(15))
            if not self._find_case_in_inbox(app_id, retry_timeout=4.0):
                raise SetupError(f"Application '{app_id}' disappeared from Inbox after setting a reminder.")
            has_reminder, before = self.cases.read_reminder_state(app_id)
            if not has_reminder:
                raise SetupError(f"Application '{app_id}' shows no reminder in the Set Reminder window after setting one.")

        new_when = self._choose_distinct_reminder_datetime(before, minutes_ahead=60)
        with self.step(f"Update reminder of application '{app_id}' to '{new_when}'"):
            ok, message = self.cases.set_reminder(app_id, new_when)
            if not ok:
                raise AssertionError(f"Updating reminder for '{app_id}' failed: '{message}'")

        with self.step(f"Verify the reminder of application '{app_id}' was updated"):
            if not self._find_case_in_inbox(app_id, retry_timeout=4.0):
                raise AssertionError(f"Application '{app_id}' was not found in Inbox after updating the reminder.")
            has_reminder, after = self.cases.read_reminder_state(app_id)
            if not has_reminder:
                raise AssertionError(f"Application '{app_id}' has no reminder after the update.")
            if before and after == before:
                raise AssertionError(f"Reminder time of '{app_id}' did not change (still '{after}').")
            # Confirm persisted display text matches the requested hour/minute (12h or 24h format)
            if after:
                from datetime import datetime as _dt
                try:
                    target_dt = _dt.strptime(new_when, "%Y-%m-%d %H:%M")
                    h12 = target_dt.strftime("%I:%M").lstrip("0").casefold()
                    h24 = target_dt.strftime("%H:%M").casefold()
                    after_low = after.casefold()
                    if h12 not in after_low and h24 not in after_low:
                        raise AssertionError(
                            f"Updated reminder display '{after}' does not match requested time '{new_when}'."
                        )
                except ValueError:
                    pass

        return {"app_id": app_id, "before": before or "existing reminder", "after": after or new_when, "message": message}

    # ------------------------------------------------------------------
    # WF-TC206 to WF-TC220: reminder delete, save, summary tabs, drafts
    # ------------------------------------------------------------------

    def delete_inbox_reminder(self, app_id: str) -> dict[str, object]:
        """Set a reminder on Inbox `app_id`, delete it via the 3 dots, and verify icon + Reminder filter removal."""
        with self.step(f"Set a reminder on application '{app_id}' to delete"):
            self.set_inbox_reminder(app_id)
        if not self._find_case_in_inbox(app_id, retry_timeout=4.0):
            raise SetupError(f"Application '{app_id}' was not found in '{self.current_username}' Inbox.")

        with self.step(f"Delete reminder of application '{app_id}' via 3 dots"):
            ok, message = self.cases.delete_reminder(app_id)
            if not ok:
                raise AssertionError(f"Deleting reminder for '{app_id}' failed: '{message}'")

        with self.step(f"Verify application '{app_id}' no longer shows a reminder or appears in Reminder filter"):
            if not self._find_case_in_inbox(app_id, retry_timeout=4.0):
                raise AssertionError(f"Application '{app_id}' was not found in Inbox after deleting the reminder.")
            if self.cases.is_row_reminder_set(app_id):
                raise AssertionError(f"Application '{app_id}' still shows a reminder icon after deleting it.")
            self.cases.filter_by_reminder(True)
            try:
                self.cases.assert_app_not_visible(app_id, timeout=5, search_first=True)
            finally:
                self.cases.filter_by_reminder(False)

        return {"app_id": app_id, "message": message}

    def save_inbox_application(self, app_id: str, tag: str = "WF207") -> dict[str, str]:
        """Open Inbox `app_id`, update an eForm field, save, and verify genuine saved status and exact field persistence."""
        self.open_and_verify_inbox_application(app_id, via="double_click")
        new_value = f"Auto {data.unique_tag(tag)}"
        with self.step("Update eForm information"):
            field = self.form.update_first_text_field(new_value)

        with self.step(f"Save application '{app_id}'"):
            ok, message = self.form.save_changes()
            if not ok:
                raise AssertionError(f"Saving application '{app_id}' failed: '{message}'")
            if not self.form.has_saved_status(save_message=message):
                raise AssertionError(
                    f"Saved status confirmation was not shown after saving application '{app_id}' (msg='{message}')."
                )

        with self.step(f"Verify updated field '{field}' persisted for application '{app_id}'"):
            self.open_and_verify_inbox_application(app_id, via="double_click")
            reopened = self.form.read_eform_field_values()
            if field in reopened:
                if reopened[field] != new_value:
                    raise AssertionError(
                        f"Field '{field}' did not persist updated value '{new_value}' after reopening "
                        f"'{app_id}' (got '{reopened[field]}')."
                    )
            elif new_value not in reopened.values():
                raise AssertionError(
                    f"Updated value '{new_value}' was not found after reopening '{app_id}'."
                )

        return {"app_id": app_id, "field": field, "value": new_value, "message": message}

    def _visible_app_ids(self, limit: int = 5) -> list[str]:
        """App IDs of the first `limit` rows currently shown in the queue table."""
        app_ids: list[str] = []
        for row in self.cases.get_visible_rows()[:limit]:
            cell = next((v for k, v in row.items() if "app id" in k.casefold()), "")
            app_id = CaseFormPage.parse_app_id_from_text(cell) or (cell.split()[0] if cell.strip() else "")
            if app_id:
                app_ids.append(app_id)
        return app_ids

    def _open_summary_from_queue(
        self,
        route: str,
        label: str,
        app_id: str,
        already_on_queue: bool = False,
    ) -> None:
        """Open Application Summary of `app_id` from a queue via its App ID link, falling back to the Summary button."""
        if not already_on_queue:
            self.open_queue(route, label)
        try:
            self.cases.open_summary(app_id, via="app_id")
            self.summary.assert_summary_loaded(app_id=app_id)
        except (AssertionError, LookupError):
            self.open_queue(route, label)
            self.cases.open_summary(app_id, via="button")
            self.summary.assert_summary_loaded(app_id=app_id)

    def verify_summary_tab(
        self,
        tab_name: str,
        queue_keys: Sequence[str] = ("inbox", "draft", "participated"),
        need_content: bool = False,
        open_attachment: bool = False,
        max_apps: int = 5,
        first_queue_only: bool = False,
    ) -> dict[str, object]:
        """Open Application Summary from queues and verify `tab_name` ('' = summary only) is shown."""
        def _flowchart() -> list[str]:
            info = self.summary.assert_process_flowchart_visible()
            return [f"{info['diagram_count']} diagram(s), {info['colored_elements']} colored element(s)"]

        checks: dict[str, Callable[[], list[str]]] = {
            "General Information": lambda: [self.summary.get_general_information()],
            "Uploaded Document": self.summary.get_uploaded_documents,
            "Generated Document": self.summary.get_generated_documents,
            "Process Map": self.summary.get_process_map_rows,
            "Process Flowchart": _flowchart,
            "Comments": self.summary.get_comments,
            "Query": self.summary.get_queries,
        }
        if tab_name and tab_name not in checks:
            raise ValueError(f"Unknown Application Summary tab '{tab_name}'.")

        checked: list[dict[str, object]] = []
        skipped: list[str] = []
        for qkey in queue_keys:
            route = data.QUEUE_ROUTES.get(qkey)
            if not route:
                raise ValueError(f"Unknown workflow queue '{qkey}'.")
            label = qkey.replace("_", " ").title()
            self.open_queue(route, label)
            app_ids = self._visible_app_ids(max_apps if need_content else 1)
            if not app_ids:
                skipped.append(qkey)
                continue

            for idx, app_id in enumerate(app_ids):
                title = f"Open Application Summary of '{app_id}' from {label}"
                with self.step(f"{title} and check '{tab_name}'" if tab_name else title):
                    self._open_summary_from_queue(route, label, app_id, already_on_queue=(idx == 0))
                    items = [i for i in checks[tab_name]() if i.strip()] if tab_name else ["summary loaded"]
                if items:
                    checked.append({"queue": qkey, "app_id": app_id, "items": items})
                    if need_content or first_queue_only:
                        break
                elif not need_content:
                    raise AssertionError(f"'{tab_name}' shows nothing for application '{app_id}' in {label}.")
            if checked and (need_content or first_queue_only):
                break

        if not checked:
            where = list(queue_keys)
            raise SetupError(
                f"No application with '{tab_name}' content was found in {where}."
                if need_content
                else f"No applications were available in {where} to open the summary."
            )

        opened = None
        if need_content and open_attachment:
            with self.step(f"Open the first '{tab_name}' attachment"):
                if tab_name == "Uploaded Document":
                    opened = self.summary.open_uploaded_document(self.download_dir)
                else:
                    opened = self.summary.open_generated_document(0)

        return {"checked": checked, "skipped": skipped, "opened": opened}

    def verify_summary_tab_role_scope(
        self,
        tab_name: str,
        admin_role: str = "approver",
        non_permitted_role: str = "no_search_user",
        queue_keys: Sequence[str] = ("participated", "inbox"),
    ) -> dict[str, object]:
        """Verify summary tab (`Process Map` / `Query`) RBAC on the SAME App ID for Admin vs Non-permitted user."""
        admin_user = self.login_as_role(admin_role)
        try:
            np_profile = cfg.get_profile(non_permitted_role)
        except cfg.WorkflowConfigError:
            np_profile = None

        has_distinct_np = (
            np_profile is not None
            and np_profile.username.strip().casefold() != admin_user.strip().casefold()
        )
        if not has_distinct_np:
            raise BlockedTest(
                f"Role-scope verification for '{tab_name}' requires a distinct non-permitted account "
                f"(different from '{admin_user}'). Configure WORKFLOW_PROFILE_{non_permitted_role.upper()}_USERNAME/PASSWORD in dms/.env."
            )

        tab_reader = (
            self.summary.get_queries if tab_name == "Query" else self.summary.get_process_map_rows
        )

        # 1. For Query tab (WF-TC215): create a deterministic shared App ID with 2 distinct threads
        #    (one to non-permitted user, one to admin/approver).
        if tab_name == "Query":
            np_user = np_profile.username
            app_id, _ = self.open_inbox_case_for_action("query", fresh=True, tag="WF215")
            q_np, _ = self.send_query_on_open_case(app_id, target_user=np_user, tag="WF215_NP")
            q_admin, _ = self.send_query_on_open_case(app_id, target_user=admin_user, tag="WF215_ADM")

            with self.step(f"Admin '{admin_user}' checks all query threads on App ID '{app_id}'"):
                qkey = self._open_summary_any_queue(app_id, queue_keys=("inbox", "participated", "query"), retry_timeout=6.0)
                admin_summary_url = self.driver.current_url or ""
                admin_items = self.summary.get_queries()
                admin_blob = " ".join(admin_items).casefold()
                if q_np.casefold() not in admin_blob or q_admin.casefold() not in admin_blob:
                    raise AssertionError(
                        f"Admin '{admin_user}' did not see both query threads on App ID '{app_id}'. "
                        f"Expected '{q_np}' and '{q_admin}', got: {admin_items}"
                    )

            with self.step(f"Non-permitted user '{np_user}' checks own-thread-only isolation on App ID '{app_id}'"):
                self.login_as_role(non_permitted_role)
                try:
                    np_qkey = self._open_summary_any_queue(
                        app_id, queue_keys=("query", "participated", "inbox"), retry_timeout=6.0
                    )
                except SetupError:
                    # Query queue rows may not expose an App ID summary link; verify query arrived in Query queue
                    # and open the exact same summary URL directly as the non-permitted user.
                    if not self._find_case_in_query(app_id, retry_timeout=6.0):
                        raise BlockedTest(
                            f"Application '{app_id}' did not appear in '{np_user}' Query/Participated/Inbox queues "
                            "after sending a query to them; verify query delivery permissions for this account."
                        )
                    if not admin_summary_url:
                        raise BlockedTest(f"Could not resolve Summary URL for App ID '{app_id}'.")
                    self.cases.open_url(admin_summary_url)
                    self.summary.assert_summary_loaded(app_id=app_id)
                    np_qkey = "query"
                np_items = self.summary.get_queries()
                np_blob = " ".join(np_items).casefold()
                if q_np.casefold() not in np_blob:
                    raise AssertionError(
                        f"Non-permitted user '{np_user}' did not see their own query thread '{q_np}' "
                        f"on App ID '{app_id}'. Got: {np_items}"
                    )
                if q_admin.casefold() in np_blob:
                    raise AssertionError(
                        f"RBAC violation: Non-permitted user '{np_user}' saw another user's query thread "
                        f"'{q_admin}' on App ID '{app_id}'!"
                    )

            return {
                "admin_user": admin_user,
                "admin_found": {"queue": qkey, "app_id": app_id, "items": admin_items},
                "non_permitted": {
                    "user": np_user,
                    "app_id": app_id,
                    "queue": np_qkey,
                    "count": len(np_items),
                    "same_app": True,
                },
            }

        # 2. For Process Map (WF-TC212): find a shared App ID that BOTH non-permitted user and admin can open
        np_user = self.login_as_role(non_permitted_role)
        np_queues = ("participated", "inbox")
        shared_candidates: list[tuple[str, str, list[str]]] = []
        for qk in np_queues:
            route = data.QUEUE_ROUTES[qk]
            label = qk.replace("_", " ").title()
            self.open_queue(route, label)
            for idx, cand_id in enumerate(self._visible_app_ids(5)):
                self._open_summary_from_queue(route, label, cand_id, already_on_queue=(idx == 0))
                np_rows = [r for r in tab_reader() if r.strip()]
                if np_rows:
                    shared_candidates.append((qk, cand_id, np_rows))
                    if len(shared_candidates) >= 3:
                        break
            if shared_candidates:
                break

        self.login_as_role(admin_role)
        for np_qk, shared_id, np_rows in shared_candidates:
            try:
                adm_qk = self._open_summary_any_queue(shared_id, queue_keys=("participated", "inbox"))
            except SetupError:
                continue
            adm_rows = [r for r in tab_reader() if r.strip()]
            if not adm_rows:
                continue
            if len(np_rows) > len(adm_rows):
                raise AssertionError(
                    f"Non-permitted user '{np_user}' saw more '{tab_name}' rows ({len(np_rows)}) "
                    f"than admin '{admin_user}' ({len(adm_rows)}) on shared App ID '{shared_id}'."
                )
            np_tok = np_user.strip().casefold()
            adm_other_rows = [r for r in adm_rows if np_tok not in r.casefold()]
            if not adm_other_rows:
                # Single-user app cannot prove non-permitted isolation; check remaining shared candidates
                continue
            leaked_np_rows = [r for r in np_rows if np_tok not in r.casefold()]
            if leaked_np_rows or len(np_rows) >= len(adm_rows):
                raise AssertionError(
                    f"RBAC violation on App ID '{shared_id}': non-permitted user '{np_user}' saw "
                    f"{len(leaked_np_rows)} other-user '{tab_name}' row(s) "
                    f"(np_rows={len(np_rows)} vs admin_rows={len(adm_rows)}; first leak: "
                    f"{leaked_np_rows[0][:120] if leaked_np_rows else 'count parity'})."
                )
            return {
                "admin_user": admin_user,
                "admin_found": {"queue": adm_qk, "app_id": shared_id, "items": adm_rows},
                "non_permitted": {
                    "user": np_user,
                    "app_id": shared_id,
                    "queue": np_qk,
                    "count": len(np_rows),
                    "same_app": True,
                },
            }

        raise BlockedTest(
            f"Could not find a shared application visible to both admin '{admin_user}' and "
            f"non-permitted user '{np_user}' to verify '{tab_name}' RBAC isolation."
        )

    def verify_comments_tab(
        self,
        queue_keys: Sequence[str] = ("participated", "inbox"),
        tag: str = "WF214",
    ) -> dict[str, object]:
        """Verify real (non-placeholder) comments appear in Summary -> Comments; creates a commented app if none exists."""
        try:
            return self.verify_summary_tab("Comments", queue_keys=queue_keys, need_content=True)
        except SetupError:
            pass

        # Create a fresh app and approve/recheck with a unique comment so Comments tab is guaranteed populated
        unique_comment = f"Automated comment {data.unique_tag(tag)}"
        app_id, _ = self.open_inbox_case_for_action("approve", fresh=True, tag=tag)
        self.form.fill_required_fields_defaults(tag=data.unique_tag(tag))
        ok, msg = self.form.submit_or_approve(comment=unique_comment)
        if not ok:
            raise AssertionError(f"Approving app '{app_id}' with comment failed: '{msg}'")
        qkey = self._open_summary_any_queue(app_id, queue_keys=("participated", "inbox"))
        items = self.summary.get_comments()
        if not items or not any(unique_comment.casefold() in line.casefold() for line in items):
            raise AssertionError(
                f"Submitted comment '{unique_comment}' did not appear in Comments tab of App ID '{app_id}'. "
                f"Got: {items}"
            )
        return {
            "checked": [{"queue": qkey, "app_id": app_id, "items": items}],
            "skipped": [],
            "opened": None,
        }

    def _pick_sample_upload_file(self) -> str:
        """Return an absolute path to a small sample file in `cfg.SAMPLE_DIR` suitable for eForm upload."""
        sample_dir = cfg.SAMPLE_DIR
        if sample_dir.is_dir():
            for ext in (".pdf", ".png", ".jpg", ".jpeg", ".txt", ".docx", ".csv"):
                matches = sorted(sample_dir.glob(f"*{ext}"))
                if matches:
                    return str(matches[0].resolve())
            any_files = sorted(p for p in sample_dir.iterdir() if p.is_file())
            if any_files:
                return str(any_files[0].resolve())
        raise SetupError(f"No sample file found in '{sample_dir}' to upload for Uploaded Document test.")

    def verify_uploaded_document(
        self,
        queue_keys: Sequence[str] = ("inbox", "participated", "draft"),
        max_apps: int = 3,
        tag: str = "WF210",
    ) -> dict[str, object]:
        """Verify Uploaded Document tab & attachment open/download; creates an app with an attachment if none is found."""
        try:
            return self.verify_summary_tab(
                "Uploaded Document",
                queue_keys=queue_keys,
                need_content=True,
                open_attachment=True,
                max_apps=max_apps,
            )
        except SetupError:
            pass

        sample_file = self._pick_sample_upload_file()
        target_process = data.get_process_name("default").strip()
        if not target_process:
            raise BlockedTest(
                "No application with 'Uploaded Document' content was found and WORKFLOW_PROCESS_DEFAULT is not set."
            )

        self.open_new_case()
        with self.step(f"Start new application for '{target_process}' and attach '{sample_file}'"):
            self.form.start_process(target_process)
            app_id = self.form.extract_app_id()
            self.form.fill_required_fields_defaults(tag=data.unique_tag(tag))
            file_inputs = [
                el for el in self.driver.find_elements("css selector", "input[type='file']")
                if "signature" not in (el.get_attribute("id") or "").lower()
                and "signature" not in (el.get_attribute("name") or "").lower()
            ]
            if not file_inputs:
                raise SetupError(f"Process '{target_process}' has no eForm file upload input.")
            file_inputs[0].send_keys(sample_file)
            self.cases.wait_for_ajax_idle()

        with self.step("Submit application with uploaded document"):
            ok, message = self.form.submit_or_approve()
            if not ok:
                raise AssertionError(f"Submitting application with uploaded document failed: '{message}'")
            app_id = app_id or self.form.parse_app_id_from_text(message) or self.form.extract_app_id()

        with self.step(f"Open Uploaded Document tab of '{app_id}' and open/download attachment"):
            qkey = self._open_summary_any_queue(app_id, queue_keys=("participated", "inbox"))
            items = [i for i in self.summary.get_uploaded_documents() if i.strip()]
            if not items:
                raise AssertionError(f"Uploaded Document tab shows nothing for newly uploaded App ID '{app_id}'.")
            opened = self.summary.open_uploaded_document(self.download_dir)

        return {
            "checked": [{"queue": qkey, "app_id": app_id, "items": items}],
            "skipped": [],
            "opened": opened,
        }

    def _find_case_in_draft(self, app_id: str, retry_timeout: float = 4.0) -> bool:
        """Check current user's Draft queue for `app_id`."""
        def _lookup() -> bool:
            self.open_draft()
            if self.cases.find_row(app_id) is not None:
                return True
            if self.cases.row_count() > 0:
                try:
                    self.cases.search(app_id)
                except LookupError:
                    return False
                return self.cases.find_row(app_id) is not None
            return False

        if _lookup():
            return True
        deadline = time.monotonic() + retry_timeout
        while time.monotonic() < deadline:
            if _lookup():
                return True
        return False

    def create_draft_application(
        self,
        process_key: str = "default",
        tag: str = "WF",
        leave_required_empty: bool = False,
        cleanup: bool = False,
    ) -> dict[str, str]:
        """Start a new application, fill it (optionally leaving one field empty), 'Save as Draft', and verify it is listed in Draft."""
        target_process = data.get_process_name(process_key).strip()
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
            self.form.fill_required_fields_defaults(
                tag=data.unique_tag(tag),
                skip_first_text=leave_required_empty,
            )

        with self.step("Save application as draft"):
            ok, message = self.form.save_as_draft()
            if not ok:
                raise AssertionError(f"Saving application as draft failed: '{message}'")
            app_id = app_id or self.form.parse_app_id_from_text(message) or self.form.extract_app_id()

        with self.step(f"Verify draft '{app_id}' is stored in the Draft queue"):
            if not app_id or not self._find_case_in_draft(app_id):
                raise AssertionError(f"Draft application '{app_id}' was not found in the Draft queue.")

        if cleanup and app_id:
            owner_role = self.current_role or "initiator"

            def _cleanup_draft() -> None:
                self.login_as_role(owner_role)
                if self._find_case_in_draft(app_id, retry_timeout=2.0):
                    self.cases.select_row(app_id)
                    self.cases.delete_selected_drafts()

            self.register_cleanup(f"delete test draft {app_id}", _cleanup_draft)

        return {"process_name": target_process, "app_id": app_id, "message": message}

    def open_and_verify_draft_application(self, app_id: str, via: str = "double_click") -> str:
        """Open draft `app_id` strictly via `'double_click'` or `'button'` (Edit icon) — no dishonest cross-fallback."""
        self.ensure_on_queue(cfg.ROUTE_DRAFT, "Draft")
        if self.cases.find_row(app_id) is None:
            self.cases.search(app_id)
        with self.step(f"Open draft '{app_id}' (via {via})"):
            self.cases.edit_draft(app_id, via=via)
            return self.form.assert_application_opened(expected_app_id=app_id)

    def delete_draft_applications(self, app_ids: Sequence[str]) -> dict[str, object]:
        """Delete one draft, then the remaining drafts together, and verify persistence after reload + search."""
        if len(app_ids) < 3:
            raise ValueError("Provide at least 3 draft App IDs (1 single delete + 2 multiple delete).")
        single, multiple = app_ids[0], list(app_ids[1:])

        with self.step(f"Delete single draft '{single}'"):
            self.open_draft()
            if self.cases.find_row(single) is None:
                self.cases.search(single)
            self.cases.select_row(single)
            ok, message = self.cases.delete_selected_drafts()
            if not ok:
                raise AssertionError(f"Deleting draft '{single}' failed: '{message}'")
            self.open_draft()
            self.cases.assert_app_not_visible(single, search_first=True)

        with self.step(f"Delete multiple drafts {multiple}"):
            self.open_draft()
            self.cases.select_rows(multiple)
            ok, message = self.cases.delete_selected_drafts()
            if not ok:
                raise AssertionError(f"Deleting drafts {multiple} failed: '{message}'")
            # Reload Draft and search each deleted ID to prove deletion persisted across refresh/pagination
            self.open_draft()
            for app_id in multiple:
                self.cases.assert_app_not_visible(app_id, search_first=True)

        return {"single": single, "multiple": multiple, "message": message}

    def submit_draft_application(self, app_id: str, tag: str = "WF220") -> dict[str, str]:
        """Open draft `app_id` via double-click, fill required fields, submit, and verify Draft removal + routing."""
        self.open_and_verify_draft_application(app_id, via="double_click")
        with self.step("Fill required eForm fields"):
            filled = self.form.fill_required_fields_defaults(tag=data.unique_tag(tag))

        with self.step(f"Submit draft application '{app_id}'"):
            ok, message = self.form.submit_or_approve()
            if not ok:
                raise AssertionError(f"Submitting draft '{app_id}' failed: '{message}'")

        with self.step(f"Verify application '{app_id}' left Draft and appears in Participated/Inbox"):
            self.open_draft()
            self.cases.assert_app_not_visible(app_id, timeout=10, search_first=True)
            self.open_participated()
            if self.cases.find_row(app_id) is None and self.cases.row_count() > 0:
                try:
                    self.cases.search(app_id)
                except LookupError:
                    pass
            in_participated = self.cases.find_row(app_id) is not None
            if not in_participated and not self._find_case_in_inbox(app_id, retry_timeout=4.0):
                raise AssertionError(
                    f"Submitted draft '{app_id}' left Draft, but was not found in My Participated or Inbox."
                )

        return {"app_id": app_id, "message": message, "filled_count": str(len(filled))}

    # ------------------------------------------------------------------
    # WF-TC221 to WF-TC235: Query, At Risk, Overdue and Unclaimed queues
    # ------------------------------------------------------------------

    def _find_case_in_query(self, app_id: str, retry_timeout: float = 4.0) -> bool:
        """Check current user's Query queue for `app_id`."""
        def _lookup() -> bool:
            self.open_query()
            if self.cases.find_row(app_id) is not None:
                return True
            if self.cases.row_count() > 0:
                try:
                    self.cases.search(app_id)
                except LookupError:
                    return False
                return self.cases.find_row(app_id) is not None
            return False

        if _lookup():
            return True
        deadline = time.monotonic() + retry_timeout
        while time.monotonic() < deadline:
            if _lookup():
                return True
        return False

    def send_inbox_query(self, tag: str = "WF221", target_role: str = "initiator") -> dict[str, str]:
        """Send a query from an open Inbox application and verify exact query text reaches the target user's Query queue."""
        approver = self.login_as_role("approver")
        app_id, _baseline = self.open_inbox_case_for_action("query", tag=tag)
        # Prefer a distinct recipient role when initiator == approver
        resolved_target_role = target_role
        target_user = cfg.get_profile(resolved_target_role).username
        if target_user.strip().casefold() == approver.strip().casefold():
            for alt_role in ("delegatee", "second_user", "approver_2", "no_search_user"):
                try:
                    alt_prof = cfg.get_profile(alt_role)
                except cfg.WorkflowConfigError:
                    continue
                if alt_prof.username.strip().casefold() != approver.strip().casefold():
                    resolved_target_role = alt_role
                    target_user = alt_prof.username
                    break

        query_text, message = self.send_query_on_open_case(app_id, target_user=target_user, tag=tag)

        def _check() -> None:
            if not self._find_case_in_query(app_id):
                raise AssertionError(f"Query for application '{app_id}' was not found in '{target_user}' Query queue.")
            row = self.cases.find_row(app_id)
            if row is not None and query_text.casefold() not in (row.text or "").casefold():
                # Search by exact query_text to confirm the new query row itself arrived
                self.cases.search(query_text)
                if self.cases.find_row(query_text) is None:
                    raise AssertionError(
                        f"Query text '{query_text}' for App ID '{app_id}' was not found in '{target_user}' Query queue."
                    )

        with self.step(f"Verify query '{query_text}' reaches '{target_user}' Query queue"):
            self.as_role(resolved_target_role, _check)

        return {"actor": approver, "app_id": app_id, "target_user": target_user, "query": query_text, "message": message}

    def answer_query_from_queue(self, tag: str = "WF222") -> dict[str, str]:
        """Open a pending query from Query queue (double-click), answer it, and verify persistence in Summary -> Query."""
        responder = self.current_username
        app_id, _baseline = self.open_query_case_for_answer(tag=tag)
        answer_text, message = self.answer_open_query(app_id, tag=tag)

        with self.step(f"Verify answer '{answer_text}' persisted in Summary -> Query tab for '{app_id}'"):
            self._open_summary_any_queue(app_id, queue_keys=("query", "participated", "inbox"))
            queries = self.summary.get_queries()
            if not any(answer_text.casefold() in item.casefold() for item in queries):
                raise AssertionError(
                    f"Submitted query answer '{answer_text}' was not found in Summary -> Query tab "
                    f"for App ID '{app_id}'. Found: {queries}"
                )

        return {"responder": responder, "app_id": app_id, "answer": answer_text, "message": message}

    def create_pending_query(self, tag: str = "WF") -> str:
        """Have the approver send a query to the current user so the Query queue has a row."""
        responder = self.current_username

        def _create() -> str:
            q_app_id, _ = self.open_inbox_case_for_action("query", fresh=True, tag=tag)
            self.send_query_on_open_case(q_app_id, target_user=responder, tag=f"{tag}_Q")
            return q_app_id

        return self.as_role("approver", _create)

    def require_queue_rows(self, queue_key: str) -> int:
        """Open `queue_key`; block the test (not fail) when the queue has no applications to work with."""
        route = data.QUEUE_ROUTES.get(queue_key)
        if not route:
            raise ValueError(f"Unknown workflow queue '{queue_key}'.")
        label = queue_key.replace("_", " ").title()
        self.open_queue(route, label)
        rows = self.cases.row_count()
        if rows <= 0:
            raise BlockedTest(
                f"{label} queue has no applications for '{self.current_username}'. "
                f"Create an application that lands in {label} first, then rerun."
            )
        return rows

    def verify_queue_list(self, queue_key: str, require_rows: bool = True) -> dict[str, object]:
        """Open a queue and verify its application list (table columns and rows) is shown."""
        route = data.QUEUE_ROUTES.get(queue_key)
        if not route:
            raise ValueError(f"Unknown workflow queue '{queue_key}'.")
        label = queue_key.replace("_", " ").title()
        self.ensure_on_queue(route, label)
        with self.step(f"Verify {label} application list is shown"):
            headers = self.cases.get_headers()
            if not any("app id" in h.casefold() for h in headers):
                raise AssertionError(f"{label} list was not shown. Table headers found: {headers}")
            rows = self.cases.row_count()
            if require_rows and rows <= 0:
                raise BlockedTest(
                    f"{label} queue has 0 applications for '{self.current_username}'. "
                    f"Create an application that lands in {label} first, then rerun."
                )
        return {"queue": queue_key, "headers": headers, "rows": rows}

    def _mark_first_row(self, kind: str) -> None:
        """Mark the first row of the open queue as priority or give it a reminder (filter test setup)."""
        app_ids = self._visible_app_ids(1)
        if not app_ids:
            raise SetupError("No application row is available to prepare the filter test.")
        if kind == "priority":
            ok, message = self.cases.toggle_priority(app_ids[0], mark=True)
        else:
            ok, message = self.cases.set_reminder(app_ids[0], data.future_reminder_datetime())
        if not ok:
            raise AssertionError(f"Preparing '{app_ids[0]}' with {kind} failed: '{message}'")

    def verify_queue_reminder_filter(
        self,
        queue_key: str,
        ensure_reminder_fn: Callable[[], None] | None = None,
    ) -> dict[str, object]:
        """Turn on the Reminder filter of `queue_key` and verify only applications with a reminder are shown."""
        route = data.QUEUE_ROUTES.get(queue_key)
        if not route:
            raise ValueError(f"Unknown workflow queue '{queue_key}'.")
        label = queue_key.replace("_", " ").title()
        self.ensure_on_queue(route, label)
        if self.cases.reminder_row_count() == 0 and ensure_reminder_fn is not None:
            ensure_reminder_fn()
            self.open_queue(route, label)

        total_rows = self.cases.assert_has_rows(queue_key)
        if self.cases.reminder_row_count() == 0:
            raise SetupError(f"No application with a reminder is available in {label} queue to filter.")

        with self.step(f"Turn on Reminder filter in {queue_key} queue"):
            self.cases.filter_by_reminder(True)
            if self.cases.row_count() == 0 and ensure_reminder_fn is not None:
                # Existing reminder icons in the table may have already expired; set a fresh future reminder and retry
                self.open_queue(route, label)
                ensure_reminder_fn()
                self.open_queue(route, label)
                self.cases.filter_by_reminder(True)
            shown_rows = self.cases.assert_all_rows_reminder()

        with self.step(f"Turn off Reminder filter in {queue_key} queue"):
            self.cases.filter_by_reminder(False)

        return {"queue": queue_key, "total_rows": total_rows, "shown_rows": shown_rows}

    def verify_queue_filters(self, queue_key: str, filters: Sequence[str] | None = None) -> dict[str, dict[str, object]]:
        """Verify each filter configured for `queue_key` (Process, Priority, Reminder)."""
        wanted = tuple(filters) if filters else data.QUEUE_FILTER_TYPES.get(queue_key, ())
        if not wanted:
            raise ValueError(f"Queue '{queue_key}' has no filters configured.")
        results: dict[str, dict[str, object]] = {}
        for name in wanted:
            if name == "Process":
                results[name] = self.verify_queue_process_filter(queue_key)
            elif name == "Priority":
                results[name] = self.verify_queue_priority_filter(
                    queue_key, ensure_priority_fn=lambda: self._mark_first_row("priority")
                )
            elif name == "Reminder":
                results[name] = self.verify_queue_reminder_filter(
                    queue_key, ensure_reminder_fn=lambda: self._mark_first_row("reminder")
                )
            elif name in ("Status", "Initiator"):
                results[name] = self.verify_queue_column_filter(queue_key, name)
            else:
                raise ValueError(f"Unsupported filter '{name}' for queue '{queue_key}'.")
        return results

    def prepare_unclaimed_application(self, tag: str = "WF") -> dict[str, object]:
        """Initiate an application whose next task routes to the Unclaimed queue of the assigned users."""
        process_name = cfg.env_str("WORKFLOW_PROCESS_UNCLAIMED")
        if not process_name:
            raise BlockedTest(
                "Set WORKFLOW_PROCESS_UNCLAIMED in dms/.env to a published Workflow process "
                "whose next task uses Self-Service (Unclaimed) assignment."
            )
        assignees = self.resolve_unclaimed_assignee_roles()
        if len(assignees) < 2:
            raise BlockedTest(
                "At least 2 distinct assigned users are required. Configure "
                "WORKFLOW_PROFILE_UNCLAIMED_USER_1_* and WORKFLOW_PROFILE_UNCLAIMED_USER_2_* in dms/.env."
            )

        initiator_username = cfg.get_profile("initiator").username
        with self.step(f"Ensure temporary unclaimed-task assignees for '{process_name}'"):
            self.ensure_temporary_unclaimed_assignments(
                process_name=process_name,
                initiator_username=initiator_username,
                assignee_usernames=[uname for _role, uname in assignees],
            )

        self.login_as_role("initiator")
        initiated = self.initiate_application(process_name=process_name, tag=data.unique_tag(tag))
        app_id = initiated["app_id"]
        if not app_id:
            raise SetupError("Could not extract App ID after initiating the unclaimed-task application.")
        return {"app_id": app_id, "assignees": assignees, "process_name": process_name}

    def prepare_unclaimed_queue(self, tag: str = "WF") -> tuple[str, str]:
        """Log in as the first assigned user and make sure their Unclaimed queue has an application."""
        assignees = self.resolve_unclaimed_assignee_roles()
        if not assignees:
            raise BlockedTest("No unclaimed-task user is configured in dms/.env.")
        role, username = assignees[0]
        self.login_as_role(role)
        self.open_unclaimed()
        if self.cases.row_count() == 0:
            self.prepare_unclaimed_application(tag=tag)
            self.login_as_role(role)
            self.open_unclaimed()
            deadline = time.monotonic() + 10
            while self.cases.row_count() == 0 and time.monotonic() < deadline:
                self.open_unclaimed()
            if self.cases.row_count() == 0:
                raise SetupError(f"The new application did not reach '{username}' Unclaimed queue.")
        return role, username

    def claim_unclaimed_application(self, tag: str = "WF231") -> dict[str, object]:
        """Claim an Unclaimed application by double click; verify it moves to Inbox and leaves the others' lists."""
        prep = self.prepare_unclaimed_application(tag=tag)
        app_id = str(prep["app_id"])
        assignees = list(prep["assignees"])
        claimer_role, claimer = assignees[0]
        others = assignees[1:]

        # Positive control: confirm other assigned user(s) actually see app_id in Unclaimed BEFORE claiming
        for role, username in others:
            with self.step(f"Positive control: verify '{app_id}' is in '{username}' Unclaimed list before claim"):
                self.login_as_role(role)
                if not self._find_case_in_unclaimed(app_id, retry_timeout=6.0):
                    raise AssertionError(
                        f"Pre-claim positive control failed: App ID '{app_id}' was not in '{username}' Unclaimed queue."
                    )

        self.login_as_role(claimer_role)
        with self.step(f"Claim application '{app_id}' by double click in '{claimer}' Unclaimed queue"):
            if not self._find_case_in_unclaimed(app_id, retry_timeout=6.0):
                raise AssertionError(f"Application '{app_id}' was not found in '{claimer}' Unclaimed queue.")
            ok, message = self.cases.claim_application(app_id)
            if not ok:
                raise AssertionError(f"Claiming application '{app_id}' failed: '{message}'")

        with self.step(f"Verify application '{app_id}' left '{claimer}' Unclaimed list and appears in Inbox"):
            self.open_unclaimed()
            self.cases.assert_app_not_visible(app_id, timeout=10, search_first=True)
            if not self._find_case_in_inbox(app_id, retry_timeout=6.0):
                raise AssertionError(f"Claimed application '{app_id}' was not found in '{claimer}' Inbox.")

        for role, username in others:
            with self.step(f"Verify application '{app_id}' is removed from '{username}' Unclaimed list"):
                self.login_as_role(role)
                self.open_unclaimed()
                self.cases.assert_app_not_visible(app_id, timeout=10, search_first=True)

        return {
            "app_id": app_id,
            "claimer": claimer,
            "claimer_role": claimer_role,
            "others": [u for _r, u in others],
            "assignees": assignees,
            "message": message,
        }

    def _find_claimed_inbox_case(self) -> tuple[str, str]:
        """Return `(app_id, process_name)` of the first claimed (`is_claimed=True`) application in Inbox."""
        try:
            pair = self.driver.execute_async_script(
                """
                var cb = arguments[arguments.length - 1];
                if (!window.jQuery) { cb(['', '']); return; }
                window.jQuery.getJSON('/api/v1/workflow/delegation/?item_status=todo&length=100&start=0', function(d) {
                    var row = (d && d.data ? d.data : []).find(function(r) { return Boolean(r && r.is_claimed); });
                    cb(row && row.app_number ? [String(row.app_number), String(row.project_name || '')] : ['', '']);
                }).fail(function() { cb(['', '']); });
                """
            )
            if pair and pair[0]:
                return str(pair[0]).strip(), str(pair[1] or "").strip()
        except Exception:
            pass
        return "", ""

    def unclaim_claimed_application(self, tag: str = "WF232") -> dict[str, object]:
        """Select a claimed Inbox application as admin (`unclaimed_user_1`), unclaim it, and verify it leaves Inbox and appears in their Unclaimed list."""
        claimer = self.login_as_role("unclaimed_user_1")
        self.open_inbox()
        app_id, process_name = self._find_claimed_inbox_case()

        if not app_id:
            self.open_unclaimed()
            rows = self.cases.get_visible_rows()
            if not rows:
                raise BlockedTest(
                    f"No claimed application in '{claimer}' Inbox and no application in '{claimer}' Unclaimed queue to claim."
                )
            first = rows[0]
            app_cell = next((v for k, v in first.items() if "app id" in k.casefold()), "")
            app_id = CaseFormPage.parse_app_id_from_text(app_cell) or (app_cell.split()[0] if app_cell.strip() else "")
            process_name = next((v for k, v in first.items() if "process" in k.casefold()), "").strip()
            with self.step(f"Claim application '{app_id}' from '{claimer}' Unclaimed queue"):
                ok_claim, claim_msg = self.cases.claim_application(app_id)
                if not ok_claim:
                    raise SetupError(f"Claiming application '{app_id}' failed: '{claim_msg}'")
            if not self._find_case_in_inbox(app_id, retry_timeout=6.0):
                raise SetupError(f"Claimed application '{app_id}' was not found in '{claimer}' Inbox.")

        assignees = self.resolve_unclaimed_assignee_roles()
        assignee_usernames = [u for _r, u in assignees] or [claimer]
        if process_name:
            with self.step(f"Ensure {assignee_usernames} are temporarily assigned to '{process_name}' unclaimed task"):
                self.ensure_temporary_unclaimed_assignments(
                    process_name=process_name,
                    initiator_username=claimer,
                    assignee_usernames=assignee_usernames,
                )

        with self.step(f"Unclaim application '{app_id}' from '{claimer}' Inbox"):
            if self.cases.find_row(app_id) is None and not self._find_case_in_inbox(app_id, retry_timeout=4.0):
                raise SetupError(f"Claimed application '{app_id}' was not found in '{claimer}' Inbox.")
            ok, message = self.cases.unclaim_application(app_id)
            if not ok:
                raise AssertionError(f"Unclaiming application '{app_id}' failed: '{message}'")

        with self.step(f"Verify application '{app_id}' is removed from '{claimer}' Inbox"):
            self.open_inbox()
            self.cases.assert_app_not_visible(app_id, timeout=10, search_first=True)

        verified_users: list[str] = []
        for role_key, username in (assignees or [("unclaimed_user_1", claimer)]):
            with self.step(f"Verify application '{app_id}' reappears in '{username}' Unclaimed list"):
                self.login_as_role(role_key)
                if not self._find_case_in_unclaimed(app_id, retry_timeout=6.0):
                    raise AssertionError(
                        f"Unclaimed application '{app_id}' was not found in assigned user '{username}' Unclaimed list."
                    )
                verified_users.append(username)

        return {"app_id": app_id, "claimer": claimer, "assignees": verified_users, "message": message}

    def preview_unclaimed_application(self, tag: str = "WF233") -> dict[str, str]:
        """Select an Unclaimed application, click Preview, and verify matched eForm history content renders."""
        _role, username = self.prepare_unclaimed_queue(tag=tag)
        app_ids = self._visible_app_ids(1)
        if not app_ids:
            raise SetupError(f"No application row is available in '{username}' Unclaimed queue.")
        app_id = app_ids[0]
        with self.step(f"Preview eForm history of application '{app_id}'"):
            preview_text = self.cases.preview_application(app_id)
            if not preview_text or len(preview_text) < 10:
                raise AssertionError(
                    f"Preview of application '{app_id}' rendered empty or missing eForm history content."
                )
            preview_low = preview_text.casefold()
            has_match_signal = (
                app_id.casefold() in preview_low
                or "task" in preview_low
                or "form" in preview_low
                or ":" in preview_text
            )
            if not has_match_signal:
                raise AssertionError(
                    f"Preview of application '{app_id}' did not contain recognizable eForm history content: "
                    f"'{preview_text[:160]}'"
                )
        return {"user": username, "app_id": app_id, "preview": preview_text}

    # ------------------------------------------------------------------
    # WF-TC236 to WF-TC247: Participated, Auto Escalation, Bulk, Global Search
    # ------------------------------------------------------------------

    def verify_queue_column_filter(self, queue_key: str, filter_name: str) -> dict[str, object]:
        """Filter `queue_key` by a Status/Initiator value taken from the first row and verify all rows match it."""
        route = data.QUEUE_ROUTES.get(queue_key)
        if not route:
            raise ValueError(f"Unknown workflow queue '{queue_key}'.")
        columns = {
            "Status": ("Status",),
            "Initiator": ("Initiator", "Sent By", "Send By", "Started By"),
        }.get(filter_name)
        if columns is None:
            raise ValueError(f"Unsupported column filter '{filter_name}'.")
        apply_filter = self.cases.filter_by_status if filter_name == "Status" else self.cases.filter_by_initiator

        label = queue_key.replace("_", " ").title()
        self.ensure_on_queue(route, label)
        # Always clear previous filters so Status and Initiator filters never stack on top of each other
        self.cases.reset_filters()
        total_rows = self.cases.assert_has_rows(queue_key)
        _filt_before, dt_total = self.cases.datatable_counts()
        column, value = "", ""
        for candidate in columns:
            value = self.cases.discover_row_values((candidate,)).get(candidate, "")
            if value:
                column = candidate
                break
        if not value:
            raise SetupError(
                f"Could not find a {filter_name} value on {label} queue. Table headers: {self.cases.get_headers()}"
            )

        with self.step(f"Filter {queue_key} by {filter_name} = '{value}'"):
            chosen = apply_filter(value)
            if filter_name == "Initiator" and self.cases.normalize(column) in ("sent by", "send by"):
                # My Participated filters by application Initiator, which may appear in DataTables row payload
                shown_rows = self.cases.assert_has_rows(f"{queue_key} {filter_name}={chosen or value}")
                token = self.cases.normalize_search_term(column, chosen or value).casefold()
                check = self.driver.execute_script(
                    """
                    var token = arguments[0];
                    if (!window.jQuery || !window.jQuery.fn.DataTable) return {checked: 0, bad: []};
                    var tbl = document.querySelector('.dataTables_scrollBody table, table.dataTable');
                    if (!tbl) return {checked: 0, bad: []};
                    var rows = window.jQuery(tbl).DataTable().rows().data().toArray();
                    var bad = [];
                    var checked = 0;
                    rows.forEach(function(r, idx) {
                        var fields = [
                            r.initiator, r.initiator_name, r.init_user, r.init_by,
                            r.created_by, r.created_by_name, r.user, r.username
                        ];
                        var who = fields.filter(Boolean).join(' ').toLowerCase().trim();
                        if (who) {
                            checked++;
                            if (who.indexOf(token) === -1) {
                                bad.push({row: idx + 1, app: r.app_number, who: who});
                            }
                        }
                    });
                    return {checked: checked, total: rows.length, bad: bad};
                    """,
                    token,
                ) or {}
                mismatches = check.get("bad") or []
                if mismatches:
                    raise AssertionError(
                        f"Initiator filter '{chosen or value}' returned non-matching row(s): {mismatches[:3]}"
                    )
                if int(check.get("checked") or 0) == 0 and shown_rows > 0:
                    # On My Participated, 'Sent by' is the last approver (may be blank on completed rows),
                    # so verify row-1's Summary -> General Information actually has Initiator == chosen/value
                    top_ids = self._visible_app_ids(1)
                    if top_ids:
                        self._open_summary_from_queue(route, label, top_ids[0], already_on_queue=True)
                        info_low = self.summary.get_general_information().casefold()
                        self.driver.execute_script(
                            "if (window.jQuery && window.jQuery.fn && window.jQuery.fn.modal) {"
                            "  window.jQuery('.modal.in, .modal.show').modal('hide');"
                            "}"
                        )
                        if token not in info_low:
                            raise AssertionError(
                                f"Initiator filter '{chosen or value}' returned top App ID '{top_ids[0]}' "
                                f"whose General Information did not contain '{token}'."
                            )
            else:
                shown_rows = self.cases.assert_all_rows_match_column(column, value)
            dt_filtered, _ = self.cases.datatable_counts()

        effective_total = max(total_rows, dt_total)
        effective_shown = dt_filtered if dt_filtered > 0 else shown_rows
        exclusion_alt = ""
        if effective_shown >= effective_total:
            exclusion_alt = self._prove_filter_exclusion(
                ("Status",) if filter_name == "Status" else ("Initiator", "Sent By", "Send By"),
                apply_filter,
                column,
                chosen or value,
            )

        self.cases.reset_filters()
        return {
            "queue": queue_key,
            "filter": filter_name,
            "value": chosen or value,
            "total_rows": effective_total,
            "shown_rows": effective_shown,
            "exclusion_verified_with": exclusion_alt,
        }

    def _open_summary_any_queue(
        self,
        app_id: str,
        queue_keys: Sequence[str] = ("inbox", "participated", "overdue", "at_risk"),
        retry_timeout: float = 0.0,
    ) -> str:
        """Open Application Summary of `app_id` from the first queue that lists it; return that queue key."""
        deadline = time.monotonic() + max(0.0, retry_timeout)
        while True:
            for qkey in queue_keys:
                route = data.QUEUE_ROUTES[qkey]
                label = qkey.replace("_", " ").title()
                self.open_queue(route, label)
                if self.cases.find_row(app_id) is None and self.cases.row_count() > 0:
                    try:
                        self.cases.search(app_id)
                    except LookupError:
                        pass
                if self.cases.find_row(app_id) is not None:
                    self._open_summary_from_queue(route, label, app_id, already_on_queue=True)
                    return qkey
            if time.monotonic() >= deadline:
                break
            time.sleep(1.0)
        raise SetupError(f"Application '{app_id}' was not found in {list(queue_keys)}.")

    def bulk_submit_inbox_applications(self, count: int = 2, tag: str = "WF243") -> dict[str, object]:
        """Initiate `count` applications, bulk submit them from Inbox and verify they are completed."""
        app_ids: list[str] = []
        for i in range(count):
            initiated = self.as_role(
                "initiator",
                lambda i=i: self.initiate_application(process_key="bulk", tag=data.unique_tag(f"{tag}_{i}")),
            )
            if not initiated["app_id"]:
                raise SetupError("Could not extract App ID after initiating a bulk submission application.")
            app_ids.append(initiated["app_id"])

        self.open_inbox()
        missing = [aid for aid in app_ids if self.cases.find_row(aid) is None]
        for app_id in missing:
            if not self._find_case_in_inbox(app_id, retry_timeout=6.0):
                raise SetupError(f"Application '{app_id}' was not found in '{self.current_username}' Inbox.")
        if missing:
            self.open_inbox()

        with self.step(f"Bulk submit applications {app_ids}"):
            self.cases.select_rows(app_ids)
            ok, message = self.cases.bulk_submit_selected(expected_count=len(app_ids))
            if not ok:
                raise AssertionError(f"Bulk submission failed: '{message}'")

        with self.step("Verify bulk submitted applications left Inbox and are recorded in My Participated"):
            self.open_inbox()
            for app_id in app_ids:
                self.cases.assert_app_not_visible(app_id, timeout=20, search_first=True)
            self.open_participated()
            for app_id in app_ids:
                if self.cases.find_row(app_id) is None and self.cases.row_count() > 0:
                    self.cases.search(app_id)
                if self.cases.find_row(app_id) is None:
                    raise AssertionError(
                        f"Bulk-submitted App ID '{app_id}' left Inbox, but was not found in My Participated."
                    )

        return {"app_ids": app_ids, "message": message}

    def _initiate_as(self, role: str, process_name: str = "", tag: str = "WF") -> str:
        """Initiate an application as `role` (then restore the current login) and return its App ID."""
        def _do() -> dict[str, str]:
            try:
                return self.initiate_application(process_name=process_name, tag=data.unique_tag(tag))
            except SetupError:
                if process_name:
                    raise
                rows = self.form.visible_elements(*self.form.PROCESS_LIST_ROWS_LOCATOR)
                if not rows:
                    raise
                first_cells = [td.text.strip() for td in rows[0].find_elements("tag name", "td") if td.text.strip()]
                fallback = (first_cells[0] if first_cells else rows[0].text.strip()).split("(")[0].strip()
                if not fallback:
                    raise
                return self.initiate_application(process_name=fallback, tag=data.unique_tag(tag))

        initiated = self.as_role(role, _do)
        if not initiated["app_id"]:
            raise SetupError(f"Could not extract App ID after initiating an application as '{role}'.")
        return initiated["app_id"]

    def _assert_globally_indexed(self, app_id: str, verifier_role: str) -> None:
        """Positive indexing control: confirm `app_id` is indexed and searchable before running negative search assertions."""
        def _check() -> None:
            self.open_inbox()
            self.global_search.search_workflow(app_id)
            self.global_search.assert_result_contains(app_id)

        with self.step(f"Positive control: confirm '{app_id}' is indexed in Workflow Global Search as '{verifier_role}'"):
            self.as_role(verifier_role, _check)

    def _discover_unassigned_process_for_user(
        self,
        target_username: str,
        exclude_process: str = "",
    ) -> str:
        """Auto-discover a published process where `target_username` is not assigned to any task."""
        if not target_username:
            return ""
        try:
            self.login_as_role("approver")
            self.open_inbox()
            found = self.driver.execute_async_script(
                """
                var uname = (arguments[0] || '').trim().toLowerCase();
                var excl = (arguments[1] || '').trim().toLowerCase();
                var cb = arguments[arguments.length - 1];
                function get(u) {
                    return new Promise(function(resolve) {
                        if (!window.jQuery) { resolve(null); return; }
                        jQuery.getJSON(u, resolve).fail(function(){ resolve(null); });
                    });
                }
                Promise.all([
                    get('/api/v1/workflow/project/?limit=200'),
                    get('/api/v1/user/?limit=1000')
                ]).then(function(pair) {
                    var projs = Array.isArray(pair[0]) ? pair[0] : ((pair[0] && (pair[0].results || pair[0].data)) || []);
                    var users = Array.isArray(pair[1]) ? pair[1] : ((pair[1] && (pair[1].results || pair[1].data)) || []);
                    var target = users.find(function(u){ return u && String(u.username || '').trim().toLowerCase() === uname; });
                    if (!target) { cb(''); return; }
                    var uid = target.id;
                    var published = projs.filter(function(p) {
                        return p && p.published && String(p.title || '').trim().toLowerCase() !== excl;
                    }).slice(0, 15);
                    (function next(idx) {
                        if (idx >= published.length) { cb(''); return; }
                        var p = published[idx];
                        get('/api/v1/workflow/task/?project_id=' + p.id).then(function(tasks) {
                            var arr = Array.isArray(tasks) ? tasks : [];
                            var assigned = arr.some(function(t) {
                                return Array.isArray(t.user) && t.user.indexOf(uid) !== -1;
                            });
                            if (!assigned && arr.length > 0) {
                                cb(String(p.title || '').trim());
                            } else {
                                next(idx + 1);
                            }
                        });
                    })(0);
                }).catch(function(){ cb(''); });
                """,
                target_username,
                exclude_process,
            )
            return str(found or "").strip()
        except Exception:
            return ""

    def verify_global_search_involved_only(
        self, searcher_role: str, other_role: str = "initiator", tag: str = "WF"
    ) -> dict[str, str]:
        """Global search finds an application the searcher is involved in, but not one they are not involved in."""
        searcher_uname = cfg.get_profile(searcher_role).username.strip().casefold()
        other_uname = cfg.get_profile(other_role).username.strip().casefold()
        if searcher_uname == other_uname:
            raise BlockedTest(
                f"Global Search isolation test requires distinct searcher ('{searcher_role}') and "
                f"creator ('{other_role}') accounts (both currently resolve to '{searcher_uname}')."
            )

        other_id = self._initiate_as(other_role, tag=f"{tag}_other")
        self._assert_globally_indexed(other_id, other_role)

        user = self.login_as_role(searcher_role)
        own_id = ""
        for route, label in ((cfg.ROUTE_PARTICIPATED, "My Participated"), (cfg.ROUTE_INBOX, "Inbox")):
            self.open_queue(route, label)
            ids = [i for i in self._visible_app_ids(5) if i != other_id]
            if ids:
                own_id = ids[0]
                break
        if not own_id:
            own_id = self._initiate_as(searcher_role, tag=f"{tag}_own")
            user = self.login_as_role(searcher_role)

        with self.step(f"Global search '{own_id}' (application '{user}' is involved in)"):
            self.global_search.search_workflow(own_id)
            self.global_search.assert_result_contains(own_id)
        with self.step(f"Global search '{other_id}' (application '{user}' is not involved in)"):
            self.global_search.search_workflow(other_id)
            self.global_search.assert_result_not_contains(other_id)
        return {"user": user, "own_app_id": own_id, "other_app_id": other_id}

    def verify_global_search_assigned(
        self, searcher_role: str, creator_role: str = "initiator", tag: str = "WF"
    ) -> dict[str, str]:
        """Global search finds own + assigned-task applications AND hides unassigned process applications."""
        process_name = cfg.env_str("WORKFLOW_PROCESS_RELATED_ASSIGNED")
        if not process_name:
            raise BlockedTest(
                "Set WORKFLOW_PROCESS_RELATED_ASSIGNED in dms/.env to a published Workflow process "
                "where the related-assigned user is assigned in a task."
            )
        assigned_id = self._initiate_as(creator_role, process_name=process_name, tag=f"{tag}_assigned")

        # Negative RBAC control: use WORKFLOW_PROCESS_RELATED_UNASSIGNED or auto-discover an unassigned process
        searcher_uname = cfg.get_profile(searcher_role).username
        unassigned_process = cfg.env_str("WORKFLOW_PROCESS_RELATED_UNASSIGNED")
        if not unassigned_process:
            unassigned_process = self._discover_unassigned_process_for_user(
                searcher_uname, exclude_process=process_name
            )
        unassigned_id = ""
        if unassigned_process and unassigned_process.strip().casefold() != process_name.strip().casefold():
            try:
                unassigned_id = self._initiate_as(
                    creator_role, process_name=unassigned_process, tag=f"{tag}_unassigned"
                )
                self._assert_globally_indexed(unassigned_id, creator_role)
            except Exception as exc:
                print(
                    f"   [Warning] Could not prepare unassigned-process negative control "
                    f"'{unassigned_process}': {type(exc).__name__}: {exc}"
                )
                unassigned_id = ""

        user = self.login_as_role(searcher_role)
        own_id = ""
        for route, label in ((cfg.ROUTE_PARTICIPATED, "My Participated"), (cfg.ROUTE_INBOX, "Inbox")):
            self.open_queue(route, label)
            ids = [i for i in self._visible_app_ids(5) if i not in (assigned_id, unassigned_id)]
            if ids:
                own_id = ids[0]
                break
        if not own_id:
            own_id = self._initiate_as(searcher_role, tag=f"{tag}_own")
            user = self.login_as_role(searcher_role)

        for label, app_id in (("own", own_id), ("assigned-task", assigned_id)):
            with self.step(f"Global search '{app_id}' ({label} application)"):
                self.global_search.search_workflow(app_id)
                self.global_search.assert_result_contains(app_id)

        if unassigned_id:
            with self.step(f"Negative RBAC: Global search '{unassigned_id}' (unassigned process) must be hidden"):
                self.global_search.search_workflow(unassigned_id)
                self.global_search.assert_result_not_contains(unassigned_id)

        return {
            "user": user,
            "own_app_id": own_id,
            "assigned_app_id": assigned_id,
            "unassigned_app_id": unassigned_id,
        }

    @staticmethod
    def _resolve_distinct_creator_role(searcher_role: str, preferred_creator: str) -> str:
        """Return a configured creator role whose username differs from `searcher_role` when available."""
        try:
            searcher_user = cfg.get_profile(searcher_role).username.strip().casefold()
        except cfg.WorkflowConfigError:
            return preferred_creator
        for candidate in (
            preferred_creator,
            "no_search_user",
            "delegatee",
            "related_unassigned_user",
            "approver_2",
        ):
            try:
                uname = cfg.get_profile(candidate).username.strip().casefold()
            except cfg.WorkflowConfigError:
                continue
            if uname and uname != searcher_user:
                return candidate
        return preferred_creator

    def verify_global_search_all(
        self, searcher_role: str = "all_search_user", creator_role: str = "initiator", tag: str = "WF"
    ) -> dict[str, str]:
        """Global search finds an application initiated by a DISTINCT user (All Process Information permission)."""
        actual_creator = self._resolve_distinct_creator_role(searcher_role, creator_role)
        searcher_uname = cfg.get_profile(searcher_role).username.strip().casefold()
        creator_uname = cfg.get_profile(actual_creator).username.strip().casefold()
        if creator_uname == searcher_uname:
            raise BlockedTest(
                f"Global All-Process Search requires a distinct creator account different from '{searcher_uname}'. "
                "Configure WORKFLOW_PROFILE_NO_SEARCH_USER_* or WORKFLOW_PROFILE_DELEGATEE_* in dms/.env."
            )

        # Collect App IDs already in searcher's own queues so we pick an uninvolved application
        self.login_as_role(searcher_role)
        searcher_own_ids: set[str] = set()
        for route, label in ((cfg.ROUTE_PARTICIPATED, "My Participated"), (cfg.ROUTE_INBOX, "Inbox")):
            self.open_queue(route, label)
            searcher_own_ids.update(self._visible_app_ids(20))

        app_id = ""
        try:
            self.login_as_role(actual_creator)
            for route, label in ((cfg.ROUTE_PARTICIPATED, "My Participated"), (cfg.ROUTE_INBOX, "Inbox")):
                self.open_queue(route, label)
                for cand in self._visible_app_ids(10):
                    if cand in searcher_own_ids:
                        continue
                    # Positive indexing control: confirm the creator themselves can find this app in Global Search
                    try:
                        self.global_search.search_workflow(cand)
                        self.global_search.assert_result_contains(cand, retries=1)
                        app_id = cand
                        break
                    except AssertionError:
                        continue
                if app_id:
                    break
        except Exception:
            app_id = ""

        if not app_id:
            app_id = self._initiate_as(actual_creator, tag=tag)
            self._assert_globally_indexed(app_id, actual_creator)

        user = self.login_as_role(searcher_role)
        with self.step(f"Global search '{app_id}' (initiated by distinct user '{actual_creator}')"):
            self.global_search.search_workflow(app_id)
            self.global_search.assert_result_contains(app_id)
        return {"user": user, "app_id": app_id, "creator_role": actual_creator}