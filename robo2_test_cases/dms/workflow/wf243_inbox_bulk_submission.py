"""
WF-TC243: Bulk Submission
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Select applications for all assignment type apart from "Manual"
3. Click on "Bulk Submission" icon
Expected: Applications should be completed & showed a log message once it is completed
"""
import common as c

TEST_CASE_ID = "WF-TC243"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Bulk Submission"


def test_inbox_bulk_submission(session: c.WorkflowSession) -> str:
    approver = session.login_as_role("approver")
    res = session.bulk_submit_inbox_applications(count=2, tag="WF243")
    return (
        f"User '{approver}' bulk submitted App IDs {res['app_ids']} from Inbox ('{res['message']}'); "
        f"all of them are completed and removed from Inbox."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_bulk_submission,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_process_key="bulk",
        required_roles=("approver", "initiator"),
    )