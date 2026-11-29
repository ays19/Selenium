"""
WF-TC186: Application Mail/System Notification (Recheck Application)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Open an application assigned at 2nd task and click "Recheck"
Expected: Back task user should get an email & system notification
"""
import common as c

TEST_CASE_ID = "WF-TC186"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Application Mail/System Notification"


def test_recheck_application_notification(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    app_id, baseline = session.open_inbox_case_for_action("recheck")
    recheck_msg = session.recheck_open_case(app_id, tag="WF186")

    back_user = session.login_as_role("back_task_user")
    notify_summary = session.verify_new_notification(app_id, baseline)
    return (
        f"Approver '{approver}' rechecked App ID '{app_id}' ({recheck_msg}). "
        f"Back task user '{back_user}': {notify_summary}"
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_recheck_application_notification,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("initiator", "approver", "back_task_user"),
        required_process_key="default",
    )
