"""
WF-TC247: Global (All Process Information) Search
1. Click on global search icon
2. Search with app id or any other eform field
3. Click on "Workflow" button
Expected: Should show searched result from all initated application
"""
import common as c

TEST_CASE_ID = "WF-TC247"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Global (All Process Information) Search"


def test_global_search_all(session: c.WorkflowSession) -> str:
    res = session.verify_global_search_all("all_search_user", creator_role="initiator", tag="WF247")
    return (
        f"User '{res['user']}' searched Workflow and found App ID '{res['app_id']}' "
        f"initiated by '{res['creator_role']}'."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_global_search_all,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("all_search_user", "initiator"),
    )