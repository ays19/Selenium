"""
WF-TC222: Query
1. Go to https://ecmv6.robo2mation.com/workflow/case/query/
2. Select a query
3. Double click on it
4. Click on "Add" icon
5. Write query answer
6. Click on "submit" button
Expected: Query answer should be sent
"""
import common as c

TEST_CASE_ID = "WF-TC222"
ROUTE = c.cfg.ROUTE_QUERY
FEATURE = "Query"


def test_query_answer(session: c.WorkflowSession) -> str:
    session.login_as_role("initiator")
    res = session.answer_query_from_queue(tag="WF222")
    return (
        f"User '{res['responder']}' opened the query of App ID '{res['app_id']}' from the Query queue "
        f"and sent the answer ({res['message']})."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_query_answer,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_process_key="default",
        required_roles=("initiator", "approver"),
    )