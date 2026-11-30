"""
WF-TC200: Inbox (Filter by Process)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Select a process
Expected: Only selected process application should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC200"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Inbox"


def test_inbox_filter_process(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    res = session.verify_queue_process_filter(
        "inbox",
        ensure_row_fn=lambda: session.ensure_inbox_case(tag="WF200"),
    )
    return (
        f"User '{approver}' filtered Inbox by Process '{res['process']}'; "
        f"{res['shown_rows']} of {res['total_rows']} row(s) shown, all of that process."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_filter_process,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )