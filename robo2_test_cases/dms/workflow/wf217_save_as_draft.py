"""
WF-TC217: Save as Draft
1. Go to https://ecmv6.robo2mation.com/workflow/case/new_case
2. Click on "Save as Draft" button
Expected: Application should be saved & stored in draft menu
"""
import common as c

TEST_CASE_ID = "WF-TC217"
ROUTE = c.cfg.ROUTE_NEW_CASE
FEATURE = "Draft"


def test_save_as_draft(session: c.WorkflowSession) -> str:
    initiator = session.login_as_role("initiator")
    draft = session.create_draft_application(tag="WF217", cleanup=True)
    return (
        f"User '{initiator}' saved '{draft['process_name']}' as draft (App ID: {draft['app_id']}) "
        f"('{draft['message']}') and it is stored in the Draft queue (cleaned up on exit)."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_save_as_draft,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("initiator",),
    )