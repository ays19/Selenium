"""
WF-TC214: Comments
1. Go to application page (inbox, draft,….completed)
2. Select an application
3. Click on "Summary" icon or click on "Application ID"
4. Go to "Comments" tab
Expected: Comments should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC214"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Comments"


def test_comments(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    res = session.verify_summary_tab("Comments", queue_keys=("participated", "inbox"), need_content=True)
    found = res["checked"][0]
    return (
        f"User '{approver}' opened Comments of App ID '{found['app_id']}' ({found['queue']}): "
        f"{len(found['items'])} comment line(s) shown."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_comments,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )