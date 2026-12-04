"""
WF-TC234: Unclaimed (Search)
1. Go to https://ecmv6.robo2mation.com/workflow/case/non_claimed
2. Search by "Process Name", "Send By", "App ID"
Expected: Only searched data should be shown & search should work for all fields
"""
import common as c

TEST_CASE_ID = "WF-TC234"
ROUTE = c.cfg.ROUTE_UNCLAIMED
FEATURE = "Unclaimed"


def test_unclaimed_search(session: c.WorkflowSession) -> str:
    _role, assignee = session.prepare_unclaimed_queue(tag="WF234")
    res = session.verify_queue_search_fields("unclaimed")
    summary = "; ".join(f"{col}='{term}' -> {matched} row(s)" for col, term, matched in res["searches"])
    return (
        f"User '{assignee}' verified Unclaimed search across {len(res['searches'])} field(s) "
        f"(total rows={res['total_rows']}): {summary}."
    )"""
WF-TC234: Unclaimed (Search)
1. Go to https://ecmv6.robo2mation.com/workflow/case/non_claimed
2. Search by "Process Name", "Send By", "App ID"
Expected: Only searched data should be shown & search should work for all fields
"""
import common as c

TEST_CASE_ID = "WF-TC234"
ROUTE = c.cfg.ROUTE_UNCLAIMED
FEATURE = "Unclaimed"


def test_unclaimed_search(session: c.WorkflowSession) -> str:
    _role, assignee = session.prepare_unclaimed_queue(tag="WF234")
    res = session.verify_queue_search_fields("unclaimed")
    summary = "; ".join(f"{col}='{term}' -> {matched} row(s)" for col, term, matched in res["searches"])
    return (
        f"User '{assignee}' verified Unclaimed search across {len(res['searches'])} field(s) "
        f"(total rows={res['total_rows']}): {summary}."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_unclaimed_search,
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


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_unclaimed_search,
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