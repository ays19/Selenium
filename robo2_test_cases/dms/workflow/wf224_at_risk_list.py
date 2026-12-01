"""
WF-TC224: At Risk
1. Go to https://ecmv6.robo2mation.com/workflow/case/risk/
Expected: Risk application list should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC224"
ROUTE = c.cfg.ROUTE_AT_RISK
FEATURE = "At Risk"


def test_at_risk_list(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    res = session.verify_queue_list("at_risk")
    return (
        f"User '{approver}' opened the At Risk queue: list shown with columns {res['headers']} "
        f"and {res['rows']} application row(s)."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_at_risk_list,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )