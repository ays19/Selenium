"""
WF-TC185: Application Mail/System Notification
1. Go to https://ecmv6.robo2mation.dev/workflow/case/new_case/
2. Initiate an application
Expected: 2nd task user should get an email & system notification
"""
import common as c

TEST_CASE_ID = "WF-TC185"
ROUTE = c.cfg.ROUTE_NEW_CASE
FEATURE = "Application Mail/System Notification"


def test_initiate_application_notification(session: c.WorkflowSession) -> str:
    process_name = c.data.get_process_name("default")
    if not process_name:
        raise c.BlockedTest(
            "Set WORKFLOW_PROCESS_DEFAULT in dms/.env (or DEFAULT_PROCESS_NAME in workflow_data.py)."
        )

    initiator_user = session.login_as_role("initiator")
    initiated = session.initiate_application(process_name=process_name)

    second_user = session.login_as_role("approver")
    keywords = [initiated["app_id"]] if initiated["app_id"] else [process_name]
    notify_summary = session.verify_system_and_email_notification(
        keywords=keywords,
        require_email=c.cfg.require_email_check(),
    )

    app_label = f" (App ID: {initiated['app_id']})" if initiated["app_id"] else ""
    return (
        f"Initiator '{initiator_user}' submitted '{process_name}'{app_label} "
        f"({initiated['message']}). 2nd task user '{second_user}': {notify_summary}"
    )


def main() -> None:
    required_env = (
        ()
        if c.data.get_process_name("default")
        else (("WORKFLOW_PROCESS_DEFAULT", "(name of an active multi-step workflow process)"),)
    )
    c.run_workflow_test(
        TEST_CASE_ID,
        test_initiate_application_notification,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_env=required_env,
        required_roles=("initiator", "approver"),
    )


if __name__ == "__main__":
    main()
