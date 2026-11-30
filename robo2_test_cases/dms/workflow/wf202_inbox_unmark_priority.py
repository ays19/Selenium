"""
WF-TC202: Inbox (Application Priority)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Uncheck on "Mark as Priority" icon of already "Marked as Priority" application
Expected: Application should be set as normal
"""
import common as c

TEST_CASE_ID = "WF-TC202"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Inbox"


def test_inbox_unmark_priority(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    app_id = session.ensure_inbox_case(tag="WF202")

    res = session.set_inbox_priority(app_id, mark=False)
    return (
        f"User '{approver}' unmarked priority of Inbox App ID '{res['app_id']}' "
        f"('{res['message']}') and it stayed {res['state']} after reload."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_unmark_priority,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )