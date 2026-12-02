"""
WF-TC246: Global (Related Process Information) Search
1. Click on global search icon
2. Users/Groups assigned in no task
3. Search with app id or any other eform field
4. Click on "Workflow" button
Expected: Should only show his/her perticipated/non-claimen/pending application.
"""
import common as c

TEST_CASE_ID = "WF-TC246"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Global (Related Process Information) Search"


def test_global_search_related_unassigned(session: c.WorkflowSession) -> str:
    res = session.verify_global_search_involved_only("related_unassigned_user", other_role="initiator", tag="WF246")
    return (
        f"User '{res['user']}' searched Workflow: found own App ID '{res['own_app_id']}' and did not find "
        f"App ID '{res['other_app_id']}' (assigned in no task)."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_global_search_related_unassigned,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("related_unassigned_user", "initiator"),
    )