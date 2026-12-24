"""
WF-TC218: Draft (Search)
1. Go to https://ecmv6.robo2mation.com/workflow/case/draft
2. Search with "App ID", "Process Name"
Expected: Only searched application should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC218"
ROUTE = c.cfg.ROUTE_DRAFT
FEATURE = "Draft"


def test_draft_search(session: c.WorkflowSession) -> str:
    initiator = session.login_as_role("initiator")
    res = session.verify_queue_search_fields(
        "draft",
        ensure_row_fn=lambda: session.create_draft_application(tag="WF218", cleanup=True),
    )
    summary = "; ".join(
        f"{col}='{term}' -> {matched} row(s)" for col, term, matched in res["searches"]
    )
    return (
        f"User '{initiator}' verified Draft search across {len(res['searches'])} field(s) "
        f"(total rows={res['total_rows']}): {summary}."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_draft_search,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("initiator",),
    )