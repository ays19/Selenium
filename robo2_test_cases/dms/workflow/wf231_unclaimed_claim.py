"""
WF-TC231: Unclaimed (Claim)
1. Go to https://ecmv6.robo2mation.com/workflow/case/non_claimed
2. Double click on an application
Expected:
1. Application should be claimed with proper confirmation message
2. After claim it will appear to users inbox & should be removed from all others non-claim list
"""
import common as c

TEST_CASE_ID = "WF-TC231"
ROUTE = c.cfg.ROUTE_UNCLAIMED
FEATURE = "Unclaimed"


def test_unclaimed_claim(session: c.WorkflowSession) -> str:
    res = session.claim_unclaimed_application(tag="WF231")
    return (
        f"User '{res['claimer']}' claimed App ID '{res['app_id']}' by double click ({res['message']}); "
        f"it appears in their Inbox and was removed from the Unclaimed list of {res['others']}."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_unclaimed_claim,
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