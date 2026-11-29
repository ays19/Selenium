"""
WF-TC186: Application Mail/System Notification (Recheck Application)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Open an application assigned at 2nd task and click "Recheck"
Expected: Back task user should get an email & system notification
"""
import time

import common as c

TEST_CASE_ID = "WF-TC186"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Application Mail/System Notification"


def _open_recheckable_case(session: c.WorkflowSession, process_name: str) -> str:
    """Open an Inbox application at a recheckable task, initiating a fresh one if needed."""
    session.open_inbox()
    row = session.cases.find_row(process_name) if process_name else session.cases.find_first_row()
    if row is not None:
        app_id = c.CaseFormPage.parse_app_id_from_text(row.text) or row.text.split()[0]
        with session.step(f"Open application '{app_id}' from Inbox"):
            session.cases.open_application(app_id, via="double_click")
        if session.form.has_recheck_button():
            return app_id

    # Initiate a fresh application as initiator so Task-2 arrives in approver's Inbox
    initiated = session.as_role(
        "initiator",
        lambda: session.initiate_application(process_name=process_name),
    )
    app_id = initiated["app_id"]
    session.open_inbox()
    target = app_id or process_name
    with session.step(f"Open newly initiated application '{target}' from Inbox"):
        session.cases.open_application(target, via="double_click")
        if not app_id:
            app_id = session.form.extract_app_id()
    if not session.form.has_recheck_button():
        raise c.SetupError(
            f"Opened application '{app_id}' in Inbox does not expose a 'Recheck' button."
        )
    return app_id


def test_recheck_application_notification(session: c.WorkflowSession) -> str:
    process_name = c.data.get_process_name("default")
    if not process_name:
        raise c.BlockedTest(
            "Set WORKFLOW_PROCESS_DEFAULT in dms/.env (or DEFAULT_PROCESS_NAME in workflow_data.py)."
        )

    approver_user = session.login_as_role("approver")
    app_id = _open_recheckable_case(session, process_name)

    before_notif_ids = session.notifications.snapshot_notification_ids()
    action_started_epoch = time.time() - 5

    with session.step(f"Recheck application '{app_id}'"):
        ok, recheck_msg = session.form.recheck(
            comment=f"Automated recheck {c.data.unique_tag('WF186')}"
        )
        if not ok:
            raise AssertionError(f"Application recheck failed: {recheck_msg}")

    back_user = session.login_as_role("back_task_user")
    ignore_ids = (
        before_notif_ids if back_user.casefold() == approver_user.casefold() else None
    )
    keywords = [app_id] if app_id else [process_name]
    notify_summary = session.verify_system_and_email_notification(
        keywords=keywords,
        require_email=c.cfg.require_email_check(),
        ignore_notification_ids=ignore_ids,
        min_email_epoch=action_started_epoch,
    )

    app_label = f"App ID: {app_id}" if app_id else process_name
    return (
        f"Approver '{approver_user}' rechecked '{process_name}' ({app_label}) "
        f"({recheck_msg}). Back task user '{back_user}': {notify_summary}"
    )


def main() -> None:
    required_env = (
        ()
        if c.data.get_process_name("default")
        else (("WORKFLOW_PROCESS_DEFAULT", "(name of an active multi-step workflow process)"),)
    )
    c.run_workflow_test(
        TEST_CASE_ID,
        test_recheck_application_notification,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_env=required_env,
        required_roles=("initiator", "approver", "back_task_user"),
    )


if __name__ == "__main__":
    main()
