"""
WF-TC220: Draft (Submit)
1. Go to https://ecmv6.robo2mation.com/workflow/case/draft
2. Double click on targetted application
3. Fill-up required field
4. Click on "submit" button
Expected: Application should be submitted from draft
"""
import common as c

TEST_CASE_ID = "WF-TC220"
ROUTE = c.cfg.ROUTE_DRAFT
FEATURE = "Draft"


def test_draft_submit(session: c.WorkflowSession) -> str:
    initiator = session.login_as_role("initiator")
    draft = session.create_draft_application(tag="WF220", leave_required_empty=True, cleanup=True)

    res = session.submit_draft_application(draft["app_id"], tag="WF220")
    return (
        f"User '{initiator}' opened Draft App ID '{res['app_id']}' via double-click, filled {res['filled_count']} "
        f"required field(s) and submitted it ('{res['message']}'); it left Draft and moved to Participated/Inbox."
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_draft_submit,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("initiator",),
    )