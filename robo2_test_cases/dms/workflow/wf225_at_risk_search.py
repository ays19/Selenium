"""
WF-TC225: At Risk (Search)
1. Go to https://ecmv6.robo2mation.com/workflow/case/risk/
2. Search by "Process Name", "Send By", "App ID"
Expected: Only searched data should be shown & search should work for all fields
"""
import common as c

TEST_CASE_ID = "WF-TC225"
ROUTE = c.cfg.ROUTE_AT_RISK
FEATURE = "At Risk"


def test_at_risk_search(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    session.require_queue_rows("at_risk")
    res = session.verify_queue_search_fields("at_risk")
    summary = "; ".join(f"{col}='{term}' -> {matched} row(s)" for col, term, matched in res["searches"])
    return (
        f"User '{approver}' verified At Risk search across {len(res['searches'])} field(s) "
        f"(total rows={res['total_rows']}): {summary}."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_at_risk_search,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )