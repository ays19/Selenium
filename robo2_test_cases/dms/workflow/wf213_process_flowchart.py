"""
WF-TC213: Process Flowchart
1. Go to application page (inbox, draft,….completed)
2. Select an application
3. Click on "Summary" icon or click on "Application ID"
4. Go to "Process Flowchart" tab
Expected: Selected applications process flowchart should be shown as per given color
"""
import common as c

TEST_CASE_ID = "WF-TC213"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Process Flowchart"


def test_process_flowchart(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    res = session.verify_summary_tab(
        "Process Flowchart",
        queue_keys=("inbox", "draft", "participated"),
        first_queue_only=False,
    )
    details = "; ".join(f"{x['queue']} ({x['app_id']}): {x['items'][0]}" for x in res["checked"])
    return (
        f"User '{approver}' verified the Process Flowchart renders for: {details}. "
        f"Queues with no applications (skipped): {res['skipped'] or 'none'}."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_process_flowchart,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )