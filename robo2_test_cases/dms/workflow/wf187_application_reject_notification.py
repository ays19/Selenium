"""
WF-TC187: Application Mail/System Notification (Reject Application)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Open an application assigned at 2nd task and click "Reject"
Expected: Initiator should get an email & system notification
"""
import common as c

TEST_CASE_ID = "WF-TC187"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Application Mail/System Notification"


def test_reject_application_notification(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    app_id, baseline = session.open_inbox_case_for_action("reject")
    reject_msg = session.reject_open_case(app_id, tag="WF187")

    initiator = session.login_as_role("initiator")
    notify_summary = session.verify_new_notification(app_id, baseline)
    return (
        f"Approver '{approver}' rejected App ID '{app_id}' ({reject_msg}). "
        f"Initiator '{initiator}': {notify_summary}"
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_reject_application_notification,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("initiator", "approver"),
        required_process_key="default",
    )
