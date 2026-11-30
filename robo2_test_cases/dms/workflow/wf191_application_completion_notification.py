"""
WF-TC191: Application Mail/System Notification (Completion of application from all approver)
1. Go to https://ecmv6.robo2mation.com/workflow/case/new_case and initiate an application
2. Open the application from approver Inbox and approve through all approver task(s) until completion
Expected: Initiator should get an email & system notification
"""
import common as c

TEST_CASE_ID = "WF-TC191"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Application Mail/System Notification"


def test_application_completion_notification(session: c.WorkflowSession) -> str:
    initiator = session.login_as_role("initiator")
    initiated = session.initiate_application(tag=c.data.unique_tag("WF191"))
    app_id = initiated["app_id"]
    if not app_id:
        raise c.SetupError("Could not extract App ID after initiating application.")

    approvals, baseline = session.complete_application_by_approvers(app_id, tag="WF191")

    session.login_as_role("initiator")
    notify_summary = session.verify_new_notification([app_id, "complet"], baseline)
    approver_summary = ", ".join(f"'{user}' ({msg})" for user, msg in approvals)
    return (
        f"Initiator '{initiator}' submitted '{initiated['process_name']}' "
        f"(App ID: {app_id}). Completed via {len(approvals)} approval step(s): "
        f"{approver_summary}. Initiator '{initiator}': {notify_summary}"
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_application_completion_notification,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("initiator", "approver"),
        required_process_key="default",
    )
