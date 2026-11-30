"""
WF-TC198: Inbox (Application Summary)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Click on "App ID" or select an application & then click on "Application Summary" button.
Expected: Application summary should be shown.
"""
import common as c

TEST_CASE_ID = "WF-TC198"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Inbox"


def test_inbox_application_summary(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    app_id = session.ensure_inbox_case(tag="WF198")

    session.open_and_verify_inbox_summary(app_id, via="app_id")
    session.open_and_verify_inbox_summary(app_id, via="button")
    return (
        f"User '{approver}' verified Application Summary for Inbox App ID '{app_id}' "
        f"via the App ID link and via the 'Application Summary' button."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_application_summary,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )