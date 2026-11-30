"""
WF-TC196: Inbox (Submit/Approve Application)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Double click on targeted application
3. Click on "Submit/Approve" button
Expected: Application should be submitted & flow to next task & system should give confirmation message
"""
import common as c

TEST_CASE_ID = "WF-TC196"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Inbox"


def test_inbox_submit_approve(session: c.WorkflowSession) -> str:
    res = session.submit_and_verify_inbox_application(tag="WF196")
    routing_note = (
        f"Moved out of '{res['approver']}' Inbox to next task ({res['next_task'] or res['next_user']})."
        if res["next_task"] or res["next_user"]
        else f"Removed from '{res['approver']}' Inbox."
    )
    return (
        f"User '{res['approver']}' submitted/approved App ID '{res['app_id']}' "
        f"({res['message']}). {routing_note}"
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_submit_approve,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("initiator", "approver"),
        required_process_key="default",
    )
