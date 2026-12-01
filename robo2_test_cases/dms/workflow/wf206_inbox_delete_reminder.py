"""
WF-TC206: Inbox (Application Reminder)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Select targetted application
3. Click on 3 dots
4. Delete reminder date & time
Expected: Reminder should be deleted
"""
import common as c

TEST_CASE_ID = "WF-TC206"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Inbox"


def test_inbox_delete_reminder(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    app_id = session.ensure_inbox_case(tag="WF206")

    res = session.delete_inbox_reminder(app_id)
    return (
        f"User '{approver}' set a reminder on Inbox App ID '{res['app_id']}' and deleted it via the 3 dots "
        f"('{res['message']}'); it is no longer listed under the Reminder filter."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_delete_reminder,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )