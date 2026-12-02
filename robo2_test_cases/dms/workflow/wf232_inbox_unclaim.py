"""
WF-TC232: Unclaimed (Unclaim)
1. Go to https://ecmv6.robo2mation.com/workflow/case/inbox/
2. Select an application which has been claimed
3. Click on "Unclaim" button
Expected:
1. Application should be unclaimed with proper confirmation message
2. After unclaim it will appear to the currently assigned users "Unclaimed" & should be removed from users inbox
"""
import common as c

TEST_CASE_ID = "WF-TC232"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Unclaimed"


def test_inbox_unclaim(session: c.WorkflowSession) -> str:
    res = session.unclaim_claimed_application(tag="WF232")
    return (
        f"User '{res['claimer']}' unclaimed App ID '{res['app_id']}' ({res['message']}); it left their Inbox "
        f"and is back in the Unclaimed list of {res['assignees']}."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_inbox_unclaim,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_env=(
            (
                "WORKFLOW_PROCESS_UNCLAIMED",
                "(published process whose next task routes to the Unclaimed Tasks queue)",
            ),
        ),
        required_roles=("initiator", "approver", "unclaimed_user_2"),
    )