"""
WF-TC203: Inbox (Filter by Priority)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Filter "Priority" application
Expected: Only priority applications should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC203"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Inbox"


def test_inbox_filter_priority(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")

    def ensure_priority_case() -> None:
        app_id = session.ensure_inbox_case(tag="WF203")
        session.set_inbox_priority(app_id, mark=True)

    res = session.verify_queue_priority_filter("inbox", ensure_priority_fn=ensure_priority_case)
    return (
        f"User '{approver}' turned on the Inbox Priority filter; "
        f"{res['shown_rows']} of {res['total_rows']} row(s) shown, all priority applications."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_filter_priority,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )