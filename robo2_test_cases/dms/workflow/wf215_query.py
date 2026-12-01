"""
WF-TC215: Query
1. Go to application page (inbox, draft,….completed)
2. Select an application
3. Click on "Summary" icon or click on "Application ID"
4. Go to "Queries" tab
Expected:
1. Non permitted user can only see his/her threads query
2. Admin or permitted user can see all users all query
"""
import common as c

TEST_CASE_ID = "WF-TC215"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Query"


def test_query_tab(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    res = session.verify_summary_tab("Query", queue_keys=("participated", "inbox"), need_content=True)
    found = res["checked"][0]
    return (
        f"User '{approver}' opened Query tab of App ID '{found['app_id']}' ({found['queue']}): "
        f"{len(found['items'])} query line(s) shown."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_query_tab,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )