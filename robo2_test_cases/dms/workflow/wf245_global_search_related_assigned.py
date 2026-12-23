"""
WF-TC245: Global (Related Process Information) Search
1. Click on global search icon
2. Users/Groups assigned in any task
3. Search with app id or any other eform field
4. Click on "Workflow" button
Expected: Should only show his/her perticipated/non-claimen/pending application. Also, show applications where he/she has been assgined in any task.
"""
import common as c

TEST_CASE_ID = "WF-TC245"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Global (Related Process Information) Search"


def test_global_search_related_assigned(session: c.WorkflowSession) -> str:
    res = session.verify_global_search_assigned("related_assigned_user", creator_role="initiator", tag="WF245")
    neg_note = (
        f" and did not find unassigned App ID '{res['unassigned_app_id']}'"
        if res.get("unassigned_app_id")
        else ""
    )
    return (
        f"User '{res['user']}' searched Workflow: found own App ID '{res['own_app_id']}' and "
        f"assigned-task App ID '{res['assigned_app_id']}'{neg_note}."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_global_search_related_assigned,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_env=(
            (
                "WORKFLOW_PROCESS_RELATED_ASSIGNED",
                "(published process where the related-assigned user is assigned in a task)",
            ),
        ),
        required_roles=("related_assigned_user", "initiator"),
    )