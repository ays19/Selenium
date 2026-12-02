"""
WF-TC238: My Participated (Search)
1. Go to https://ecmv6.robo2mation.com/workflow/case/participated
2. Search by "Process Name", "Send By", "App ID"
Expected: Only searched data should be shown & search should work for all fields
"""
import common as c

TEST_CASE_ID = "WF-TC238"
ROUTE = c.cfg.ROUTE_PARTICIPATED
FEATURE = "My Participated"


def test_participated_search(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    session.require_queue_rows("participated")
    res = session.verify_queue_search_fields("participated")
    summary = "; ".join(f"{col}='{term}' -> {matched} row(s)" for col, term, matched in res["searches"])
    return (
        f"User '{approver}' verified My Participated search across {len(res['searches'])} field(s) "
        f"(total rows={res['total_rows']}): {summary}."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_participated_search,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )