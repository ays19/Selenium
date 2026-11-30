"""
WF-TC192: Application Mail/System Notification (Unclaim Tasks Queue Mail)
1. Go to https://ecmv6.robo2mation.com/workflow/case/new_case
2. Initiate an application whose next task routes to the Unclaimed Tasks queue (/workflow/case/non_claimed)
Expected: All assigned users should get an email & system notification
"""
import common as c

TEST_CASE_ID = "WF-TC192"
ROUTE = c.cfg.ROUTE_UNCLAIMED
FEATURE = "Application Mail/System Notification"


def test_unclaim_tasks_queue_notification(session: c.WorkflowSession) -> str:
    process_name = c.cfg.env_str("WORKFLOW_PROCESS_UNCLAIMED")
    if not process_name:
        raise c.BlockedTest(
            "Set WORKFLOW_PROCESS_UNCLAIMED in dms/.env to a published Workflow process "
            "whose next task uses Self-Service (Unclaimed) assignment."
        )

    assignees = session.resolve_unclaimed_assignee_roles()
    if len(assignees) < 2:
        raise c.BlockedTest(
            "At least 2 distinct assigned users are required for WF-TC192. "
            "Configure WORKFLOW_PROFILE_UNCLAIMED_USER_1_* and WORKFLOW_PROFILE_UNCLAIMED_USER_2_* in dms/.env."
        )

    initiator_username = c.cfg.get_profile("initiator").username
    with session.step(
        f"Ensure temporary unclaimed-task assignees for '{process_name}' "
        f"(initiator='{initiator_username}', assignees={[u for _, u in assignees]})"
    ):
        session.ensure_temporary_unclaimed_assignments(
            process_name=process_name,
            initiator_username=initiator_username,
            assignee_usernames=[uname for _role, uname in assignees],
        )

    initiator = session.login_as_role("initiator")
    baseline = session.snapshot_alert_baseline()
    initiated = session.initiate_application(
        process_name=process_name,
        tag=c.data.unique_tag("WF192"),
    )
    app_id = initiated["app_id"]
    if not app_id:
        raise c.SetupError("Could not extract App ID after initiating unclaimed-task application.")

    per_user_alerts, email_note = session.verify_unclaimed_queue_and_notifications(
        app_id,
        baseline=baseline,
        assignee_roles=[role for role, _uname in assignees],
    )
    user_summary = "; ".join(f"'{user}' ('{msg}')" for user, msg in per_user_alerts)
    return (
        f"Initiator '{initiator}' submitted '{initiated['process_name']}' "
        f"(App ID: {app_id}) ({initiated['message']}). "
        f"Unclaimed queue & system notifications verified for {len(per_user_alerts)} assigned user(s): "
        f"{user_summary}. {email_note}"
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_unclaim_tasks_queue_notification,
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
