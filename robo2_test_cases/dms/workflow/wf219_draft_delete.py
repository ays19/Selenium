"""
WF-TC219: Draft (Delete)
1. Go to https://ecmv6.robo2mation.com/workflow/case/draft
2. Select single, multiple or all application
3. Click on "Delete" icon
Expected: Selected applications should be deleted
"""
import common as c

TEST_CASE_ID = "WF-TC219"
ROUTE = c.cfg.ROUTE_DRAFT
FEATURE = "Draft"


def test_draft_delete(session: c.WorkflowSession) -> str:
    initiator = session.login_as_role("initiator")
    app_ids = [session.create_draft_application(tag=f"WF219_{i}", cleanup=True)["app_id"] for i in range(3)]

    res = session.delete_draft_applications(app_ids)
    return (
        f"User '{initiator}' deleted single Draft App ID '{res['single']}' and multiple Draft App IDs "
        f"{res['multiple']} ('{res['message']}'); none of them is listed in the Draft queue anymore."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_draft_delete,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("initiator",),
    )