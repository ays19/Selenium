"""
WF-TC240: My Participated (Filter)
1. Go to https://ecmv6.robo2mation.com/workflow/case/participated
2. Select a status or initiator
Expected: Only filtered applications should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC240"
ROUTE = c.cfg.ROUTE_PARTICIPATED
FEATURE = "My Participated"


def test_participated_status_initiator_filter(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    session.require_queue_rows("participated")
    res = session.verify_queue_filters("participated", filters=("Status", "Initiator"))
    summary = "; ".join(f"{name} '{r['value']}': {r['shown_rows']} of {r['total_rows']} row(s)" for name, r in res.items())
    return f"User '{approver}' verified My Participated filters ({summary}); only matching applications were shown."


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_participated_status_initiator_filter,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )