"""
WF-TC236: Unclaimed (Filter)
1. Go to https://ecmv6.robo2mation.com/workflow/case/non_claimed
2. Select a process
Expected: Only selected process application should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC236"
ROUTE = c.cfg.ROUTE_UNCLAIMED
FEATURE = "Unclaimed"


def test_unclaimed_process_filter(session: c.WorkflowSession) -> str:
    _role, assignee = session.prepare_unclaimed_queue(tag="WF236")
    res = session.verify_queue_process_filter("unclaimed")
    return (
        f"User '{assignee}' filtered Unclaimed by Process '{res['process']}'; "
        f"{res['shown_rows']} of {res['total_rows']} row(s) shown, all of that process."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_unclaimed_process_filter,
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