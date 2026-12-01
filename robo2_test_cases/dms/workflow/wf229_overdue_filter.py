"""
WF-TC229: Overdue (Filter)
1. Go to https://ecmv6.robo2mation.com/workflow/case/overdue/
2. Filter by "Process", "Priority" or "Reminder"
Expected: Only selected process application should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC229"
ROUTE = c.cfg.ROUTE_OVERDUE
FEATURE = "Overdue"


def test_overdue_filter(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    session.require_queue_rows("overdue")
    res = session.verify_queue_filters("overdue")
    summary = "; ".join(f"{name}: {r['shown_rows']} of {r['total_rows']} row(s)" for name, r in res.items())
    return f"User '{approver}' verified Overdue filters ({summary}); only matching applications were shown."


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_overdue_filter,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )