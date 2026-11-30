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
    res = session.run_inbox_action_notification_flow(
        action="recheck",
        recipient_role="back_task_user",
        event_key="recheck",
        tag="WF186",
    )
    return (
        f"Approver '{res['actor']}' rechecked App ID '{res['app_id']}' ({res['action_msg']}). "
        f"Back task user '{res['recipient']}': {res['notify_summary']}"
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
