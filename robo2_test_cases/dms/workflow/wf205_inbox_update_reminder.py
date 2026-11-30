"""
WF-TC205: Inbox (Application Reminder)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Select targetted application
3. Click on "Set Reminder" button
4. Give reminder date & time
Expected: Reminder should be updated & an email & system notification should be shown on the given time
"""
import common as c

TEST_CASE_ID = "WF-TC205"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Inbox"


def test_inbox_update_reminder(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    app_id = session.ensure_inbox_case(tag="WF205")

    res = session.update_inbox_reminder(app_id)
    return (
        f"User '{approver}' updated the reminder of Inbox App ID '{res['app_id']}' "
        f"from '{res['before']}' to '{res['after']}' ('{res['message']}')."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_update_reminder,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )