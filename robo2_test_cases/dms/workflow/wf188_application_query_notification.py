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
    approver = session.login_as_role("approver")
    app_id, baseline = session.open_inbox_case_for_action("query")
    target_user = c.cfg.get_profile("initiator").username
    _query_text, query_msg = session.send_query_on_open_case(
        app_id, target_user=target_user, tag="WF188"
    )

    concerned_user = session.login_as_role("initiator")
    notify_summary = session.verify_new_notification(app_id, baseline)
    return (
        f"User '{approver}' sent query on App ID '{app_id}' ({query_msg}). "
        f"Concerned user '{concerned_user}': {notify_summary}"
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
