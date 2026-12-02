"""
WF-TC233: Unclaimed (Preview)
1. Go to https://ecmv6.robo2mation.com/workflow/case/non_claimed
2. Select an application
3. Click on "Preview" icon for single or multiple eForm
Expected: Matched eForm history should be shown
"""
import common as c

TEST_CASE_ID = "WF-TC233"
ROUTE = c.cfg.ROUTE_UNCLAIMED
FEATURE = "Unclaimed"


def test_unclaimed_preview(session: c.WorkflowSession) -> str:
    res = session.preview_unclaimed_application(tag="WF233")
    return (
        f"User '{res['user']}' previewed App ID '{res['app_id']}' from the Unclaimed queue; "
        f"eForm history shown ({len(res['preview'])} characters)."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_unclaimed_preview,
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