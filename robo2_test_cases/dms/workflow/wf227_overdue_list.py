"""
WF-TC227: Overdue
1. Go to https://ecmv6.robo2mation.com/workflow/case/overdue/
Expected: Overdue application list should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC227"
ROUTE = c.cfg.ROUTE_OVERDUE
FEATURE = "Overdue"


def test_overdue_list(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    res = session.verify_queue_list("overdue")
    return (
        f"User '{approver}' opened the Overdue queue: list shown with columns {res['headers']} "
        f"and {res['rows']} application row(s)."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_overdue_list,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )