"""
WF-TC195: Inbox (Open Application)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Double click on targeted application or select an application then click on "Open Application" button
Expected: Application should be opened
"""
import common as c

TEST_CASE_ID = "WF-TC195"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Inbox"


def test_open_inbox_application(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    app_id = session.ensure_inbox_case(tag="WF195")

    opened_dbl = session.open_and_verify_inbox_application(app_id, via="double_click")
    opened_btn = session.open_and_verify_inbox_application(app_id, via="button")
    return (
        f"User '{approver}' verified opening Inbox App ID '{app_id}' via double-click "
        f"(opened: '{opened_dbl}') and via 'Open Application' button (opened: '{opened_btn}')."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_open_inbox_application,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )
