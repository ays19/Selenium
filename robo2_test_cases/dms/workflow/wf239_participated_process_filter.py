"""
WF-TC239: My Participated (Filter)
1. Go to https://ecmv6.robo2mation.com/workflow/case/participated
2. Select a process
Expected: Only filtered applications should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC239"
ROUTE = c.cfg.ROUTE_PARTICIPATED
FEATURE = "My Participated"


def test_participated_process_filter(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    session.require_queue_rows("participated")
    res = session.verify_queue_process_filter("participated")
    return (
        f"User '{approver}' filtered My Participated by Process '{res['process']}'; "
        f"{res['shown_rows']} of {res['total_rows']} row(s) shown, all of that process."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_participated_process_filter,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )