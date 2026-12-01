"""
WF-TC212: Process Map
1. Go to application page (inbox, draft,….completed)
2. Select an application
3. Click on "Summary" icon or click on "Application ID"
4. Go to "Process Map" tab
Expected:
1. Non permitted user can only see his/her partcipated tasks eForm history
2. Admin or permitted user can see all users all tasks eForm history
"""
import common as c

TEST_CASE_ID = "WF-TC212"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Process Map"


def test_process_map(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    res = session.verify_summary_tab("Process Map", queue_keys=("participated", "inbox"), need_content=True)
    found = res["checked"][0]
    return (
        f"User '{approver}' opened Process Map of App ID '{found['app_id']}' ({found['queue']}): "
        f"{len(found['items'])} row(s) of eForm history shown."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_process_map,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )