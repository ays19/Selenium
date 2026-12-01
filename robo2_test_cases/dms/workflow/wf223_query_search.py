"""
WF-TC223: Query (Search)
1. Go to https://ecmv6.robo2mation.com/workflow/case/query/
2. Search by "Query", "Process Name", "Send By", "App ID"
Expected: Only searched query should be shown & search should work for all fields
"""
import common as c

TEST_CASE_ID = "WF-TC223"
ROUTE = c.cfg.ROUTE_QUERY
FEATURE = "Query"


def test_query_search(session: c.WorkflowSession) -> str:
    initiator = session.login_as_role("initiator")
    res = session.verify_queue_search_fields("query", ensure_row_fn=lambda: session.create_pending_query(tag="WF223"))
    summary = "; ".join(f"{col}='{term}' -> {matched} row(s)" for col, term, matched in res["searches"])
    return (
        f"User '{initiator}' verified Query search across {len(res['searches'])} field(s) "
        f"(total rows={res['total_rows']}): {summary}."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_query_search,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_process_key="default",
        required_roles=("initiator", "approver"),
    )