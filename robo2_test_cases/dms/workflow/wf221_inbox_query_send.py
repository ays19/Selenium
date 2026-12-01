"""
WF-TC221: Query
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Open an application
3. Click on "Query" icon
4. Click on "Add" icon
5. Write query, select user
6. Click on "Save" button
Expected: Query should be sent to selected user
"""
import common as c

TEST_CASE_ID = "WF-TC221"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Query"


def test_inbox_query_send(session: c.WorkflowSession) -> str:
    res = session.send_inbox_query(tag="WF221", target_role="initiator")
    return (
        f"User '{res['actor']}' sent query on App ID '{res['app_id']}' to '{res['target_user']}' "
        f"({res['message']}); it is listed in the selected user's Query queue."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_query_send,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_process_key="default",
        required_roles=("approver", "initiator"),
    )