"""
WF-TC199: Inbox (eForm Reuse)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Select a process
3. Click on "eForm Reuse" button
Expected: New application of that selected process should be opened by filling up all the data (same as "Initiator" task).
"""
import common as c

TEST_CASE_ID = "WF-TC199"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Inbox"


def test_inbox_eform_reuse(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    app_id = session.ensure_inbox_case(tag="WF199")

    res = session.verify_inbox_eform_reuse(app_id)
    return (
        f"User '{approver}' clicked 'eForm Reuse' for Inbox App ID '{res['app_id']}'; "
        f"a new application opened with {res['filled']} filled field(s), "
        f"{len(res['matched'])} matching the source application."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_eform_reuse,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )