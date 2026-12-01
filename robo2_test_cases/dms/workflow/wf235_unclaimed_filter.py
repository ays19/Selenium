"""
WF-TC235: Unclaimed (Filter)
1. Go to https://ecmv6.robo2mation.com/workflow/case/non_claimed
2. Select a process
Expected: Only filtered application should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC235"
ROUTE = c.cfg.ROUTE_UNCLAIMED
FEATURE = "Unclaimed"


def test_unclaimed_filter(session: c.WorkflowSession) -> str:
    _role, assignee = session.prepare_unclaimed_queue(tag="WF235")
    res = session.verify_queue_filters("unclaimed")
    summary = "; ".join(f"{name}: {r['shown_rows']} of {r['total_rows']} row(s)" for name, r in res.items())
    return f"User '{assignee}' verified Unclaimed filters ({summary}); only matching applications were shown."


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_unclaimed_filter,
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