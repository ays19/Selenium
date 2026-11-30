"""
WF-TC185: Application Mail/System Notification
1. Go to https://ecmv6.robo2mation.com/workflow/case/new_case
2. Initiate an application
Expected: 2nd task user should get an email & system notification
"""
import common as c

TEST_CASE_ID = "WF-TC185"
ROUTE = c.cfg.ROUTE_NEW_CASE
FEATURE = "Application Mail/System Notification"


def test_initiate_application_notification(session: c.WorkflowSession) -> str:
    initiator = session.login_as_role("initiator")
    baseline = session.snapshot_alert_baseline()
    initiated = session.initiate_application(tag=c.data.unique_tag("WF185"))
    app_id = initiated["app_id"] or initiated["process_name"]

    mail_kw = c.data.build_notification_keywords("initiate", app_id, channel="email")
    email_watch = session.start_email_watch(
        mail_kw, min_email_epoch=float(baseline["epoch"])
    )

    approver = session.login_as_role("approver")
    notify_summary = session.verify_event_notification(
        "initiate", app_id, baseline=baseline, email_watch=email_watch
    )
    return (
        f"Initiator '{initiator}' submitted '{initiated['process_name']}' "
        f"(App ID: {initiated['app_id']}) ({initiated['message']}). "
        f"2nd task user '{approver}': {notify_summary}"
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_initiate_application_notification,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("initiator", "approver"),
        required_process_key="default",
    )
