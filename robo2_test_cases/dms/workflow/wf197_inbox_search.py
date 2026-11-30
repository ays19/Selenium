"""
WF-TC197: Inbox (Search)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Search with "App ID", "Process Name", "Task" & "Sent By"
Expected: Only searched application should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC197"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Inbox"


def test_inbox_search(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    res = session.verify_queue_search_fields(
        "inbox",
        ensure_row_fn=lambda: session.ensure_inbox_case(tag="WF197"),
    )
    summary = "; ".join(
        f"{col}='{term}' -> {matched} row(s)" for col, term, matched in res["searches"]
    )
    return (
        f"User '{approver}' verified Inbox search across {len(res['searches'])} field(s) "
        f"(total rows={res['total_rows']}): {summary}."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_search,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )
