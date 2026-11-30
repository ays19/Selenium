"""
WF-TC193: Application Mail/System Notification (Overdue Application)
1. Go to https://ecmv6.robo2mation.com/workflow/case/overdue/
2. Verify an overdue application (or initiate and wait when WORKFLOW_OVERDUE_WAIT_SECONDS > 0)
Expected: Concerned person should get an email & system notification
"""
import common as c

TEST_CASE_ID = "WF-TC193"
ROUTE = c.cfg.ROUTE_OVERDUE
FEATURE = "Application Mail/System Notification"


def test_overdue_application_notification(session: c.WorkflowSession) -> str:
    prepared = session.prepare_overdue_application(
        process_key="overdue",
        app_id=c.cfg.OVERDUE_APP_ID,
        wait_seconds=c.cfg.OVERDUE_WAIT_SECONDS,
        role_key="overdue_user",
        tag="WF193",
    )
    app_id = str(prepared["app_id"])
    process_name = str(prepared["process_name"])
    concerned_user = str(prepared["concerned_user"])

    notify_summary = session.verify_overdue_notification(
        app_id=app_id,
        process_name=process_name,
        min_email_epoch=prepared["min_email_epoch"],
        baseline=prepared["baseline"],
    )
    return (
        f"Verified overdue application '{app_id}' (Process: '{process_name}') "
        f"in /workflow/case/overdue/ for concerned user '{concerned_user}': {notify_summary}"
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_overdue_application_notification,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("overdue_user",),
    )
