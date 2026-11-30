"""
WF-TC188: Application Mail/System Notification (Query to Application)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Open an application and send a query to a concerned user
Expected: Concerned person should get an email & system notification
"""
import common as c

TEST_CASE_ID = "WF-TC188"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Application Mail/System Notification"


def test_query_application_notification(session: c.WorkflowSession) -> str:
    res = session.run_inbox_action_notification_flow(
        action="query",
        recipient_role="initiator",
        event_key="query",
        tag="WF188",
        target_user_role="initiator",
    )
    return (
        f"User '{res['actor']}' sent query on App ID '{res['app_id']}' ({res['action_msg']}). "
        f"Concerned user '{res['recipient']}': {res['notify_summary']}"
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_query_application_notification,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("initiator", "approver"),
        required_process_key="default",
    )
