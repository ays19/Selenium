"""
WF-TC209: General Information (Application Information)
1. Go to application page (inbox, draft,….completed)
2. Select an application
3. Click on "Summary" icon or click on "Application ID"
Expected: Application information should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC209"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "General Information"


def test_general_information(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    res = session.verify_summary_tab(
        "General Information",
        queue_keys=("inbox", "draft", "participated"),
        first_queue_only=False,
    )
    queues = [f"{x['queue']} ({x['app_id']})" for x in res["checked"]]
    return (
        f"User '{approver}' verified General Information is shown in Application Summary for: {queues}. "
        f"Queues with no applications (skipped): {res['skipped'] or 'none'}."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_general_information,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )