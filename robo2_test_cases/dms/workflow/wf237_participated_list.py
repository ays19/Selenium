"""
WF-TC237: My Participated
1. Go to https://ecmv6.robo2mation.com/workflow/case/participated
Expected: All completed (Participated) application should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC237"
ROUTE = c.cfg.ROUTE_PARTICIPATED
FEATURE = "My Participated"


def test_participated_list(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    res = session.verify_queue_list("participated")
    return (
        f"User '{approver}' opened My Participated: list shown with columns {res['headers']} "
        f"and {res['rows']} application row(s)."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_participated_list,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )