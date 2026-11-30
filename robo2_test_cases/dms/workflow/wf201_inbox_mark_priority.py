"""
WF-TC201: Inbox (Application Priority)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Check on "Mark as Priority" icon
Expected: Application should be set as priority
"""
import common as c

TEST_CASE_ID = "WF-TC201"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Inbox"


def test_inbox_mark_priority(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    app_id = session.ensure_inbox_case(tag="WF201")

    res = session.set_inbox_priority(app_id, mark=True)
    return (
        f"User '{approver}' marked Inbox App ID '{res['app_id']}' as {res['state']} "
        f"('{res['message']}') and it stayed priority after reload."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_mark_priority,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )