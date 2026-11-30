"""
WF-TC204: Inbox (Application Reminder)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Select targetted application
3. Click on "Set Reminder" button
4. Give reminder date & time
Expected: Reminder should be set & an email & system notification should be shown on the given time
"""
import common as c

TEST_CASE_ID = "WF-TC204"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Inbox"


def test_inbox_set_reminder(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    app_id = session.ensure_inbox_case(tag="WF204")

    res = session.set_inbox_reminder(app_id)
    return (
        f"User '{approver}' set reminder '{res['reminder']}' on Inbox App ID '{res['app_id']}' "
        f"('{res['message']}'); it is listed under the Reminder filter."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_set_reminder,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )