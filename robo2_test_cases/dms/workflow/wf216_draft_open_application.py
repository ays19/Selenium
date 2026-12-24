"""
WF-TC216: Draft
1. Go to https://ecmv6.robo2mation.com/workflow/case/draft
2. Double click on targetted application or select application & click on "Open Application" icon
Expected: Drafted application should be opened
"""
import common as c

TEST_CASE_ID = "WF-TC216"
ROUTE = c.cfg.ROUTE_DRAFT
FEATURE = "Draft"


def test_draft_open_application(session: c.WorkflowSession) -> str:
    initiator = session.login_as_role("initiator")
    draft = session.create_draft_application(tag="WF216", cleanup=True)
    app_id = draft["app_id"]

    opened_dbl = session.open_and_verify_draft_application(app_id, via="double_click")
    opened_btn = session.open_and_verify_draft_application(app_id, via="button")
    return (
        f"User '{initiator}' verified opening Draft App ID '{app_id}' via double-click "
        f"(opened: '{opened_dbl}') and via the Edit icon (opened: '{opened_btn}')."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_draft_open_application,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("initiator",),
    )