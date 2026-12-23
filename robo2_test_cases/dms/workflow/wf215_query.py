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
    res = session.verify_summary_tab_role_scope(
        "Query",
        admin_role="approver",
        non_permitted_role="no_search_user",
        queue_keys=("participated", "inbox"),
    )
    found = res["admin_found"]
    msg = (
        f"Admin '{res['admin_user']}' opened Query tab of App ID '{found['app_id']}' ({found['queue']}): "
        f"{len(found['items'])} query entry/entries shown."
    )
    np = res.get("non_permitted")
    if np and np.get("app_id"):
        msg += (
            f" Non-permitted user '{np['user']}' saw only own thread ({np['count']} entry/entries) "
            f"on same App ID '{np['app_id']}' ({np['queue']})."
        )
    return msg


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_query_tab,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )