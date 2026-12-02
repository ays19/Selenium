"""
WF-TC244: Global Search (Without any search permission)
1. Click on global search icon
2. Search with app id or any other eform field
3. Click on "Workflow" button
Expected: Should show searched result from only those applications where users involved (initiate or approve, recheck, reject)
"""
import common as c

TEST_CASE_ID = "WF-TC244"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Global Search (Without any search permission)"


def test_global_search_no_permission(session: c.WorkflowSession) -> str:
    res = session.verify_global_search_involved_only("no_search_user", other_role="initiator", tag="WF244")
    return (
        f"User '{res['user']}' searched Workflow: found own App ID '{res['own_app_id']}' and did not find "
        f"App ID '{res['other_app_id']}' (not involved)."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_global_search_no_permission,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("no_search_user", "initiator"),
    )