"""
WF-TC190: Application Mail/System Notification (Application submission to a delegated user)
1. Delegate an approver's tasks to a delegatee user
2. Go to https://ecmv6.robo2mation.com/workflow/case/new_case and submit an application
Expected: Concerned person should get an email & system notification
"""
import common as c

TEST_CASE_ID = "WF-TC190"
ROUTE = c.cfg.ROUTE_NEW_CASE
FEATURE = "Application Mail/System Notification"


def test_delegated_application_notification(session: c.WorkflowSession) -> str:
    delegator, delegatee = session.setup_temporary_delegation("approver", "delegatee")
    initiator = session.login_as_role("initiator")
    baseline = session.snapshot_alert_baseline()
    initiated = session.initiate_application()
    keyword = initiated["app_id"] or initiated["process_name"]

    session.login_as_role("delegatee")
    notify_summary = session.verify_new_notification(keyword, baseline)
    return (
        f"Delegator '{delegator}' delegated tasks to '{delegatee}'. "
        f"Initiator '{initiator}' submitted '{initiated['process_name']}' "
        f"(App ID: {initiated['app_id']}) ({initiated['message']}). "
        f"Delegated user '{delegatee}': {notify_summary}"
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_delegated_application_notification,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("initiator", "approver", "delegatee"),
        required_process_key="default",
    )
