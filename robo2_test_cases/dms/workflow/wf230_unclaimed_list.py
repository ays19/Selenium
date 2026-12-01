"""
WF-TC230: Unclaimed
1. Go to https://ecmv6.robo2mation.com/workflow/case/non_claimed
Expected: Unclaimed application should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC230"
ROUTE = c.cfg.ROUTE_UNCLAIMED
FEATURE = "Unclaimed"


def test_unclaimed_list(session: c.WorkflowSession) -> str:
    _role, assignee = session.prepare_unclaimed_queue(tag="WF230")
    res = session.verify_queue_list("unclaimed")
    return (
        f"User '{assignee}' opened the Unclaimed queue: list shown with columns {res['headers']} "
        f"and {res['rows']} application row(s)."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_unclaimed_list,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_env=(
            (
                "WORKFLOW_PROCESS_UNCLAIMED",
                "(published process whose next task routes to the Unclaimed Tasks queue)",
            ),
        ),
        required_roles=("initiator", "approver", "unclaimed_user_2"),
    )