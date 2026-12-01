"""
WF-TC207: Inbox (Save Application)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Open targetted application
3. Update eForm information and click Save
Expected: Application changes should be saved and persisted
"""
import common as c

TEST_CASE_ID = "WF-TC207"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Inbox"


def test_inbox_save_application(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    app_id = session.ensure_inbox_case(tag="WF207")

    res = session.save_inbox_application(app_id, tag="WF207")
    return (
        f"User '{approver}' updated field '{res['field']}' to '{res['value']}' on Inbox App ID "
        f"'{res['app_id']}' and saved it ('{res['message']}'); the value persisted after reopening."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_save_application,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )