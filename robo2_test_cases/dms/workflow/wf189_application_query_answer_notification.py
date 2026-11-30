"""
WF-TC189: Application Mail/System Notification (Query Answer to Application)
1. Go to https://ecmv6.robo2mation.com/workflow/case/query/
2. Open a pending query and submit a query answer
Expected: Concerned person should get an email & system notification
"""
import common as c

TEST_CASE_ID = "WF-TC189"
ROUTE = c.cfg.ROUTE_QUERY
FEATURE = "Application Mail/System Notification"


def test_query_answer_notification(session: c.WorkflowSession) -> str:
    responder = session.login_as_role("initiator")
    app_id, baseline = session.open_query_case_for_answer(tag="WF189")
    _answer_text, answer_msg = session.answer_open_query(app_id, tag="WF189")

    mail_kw = c.data.build_notification_keywords("query_answer", app_id, channel="email")
    email_watch = session.start_email_watch(
        mail_kw, min_email_epoch=float(baseline["epoch"])
    )

    concerned_user = session.login_as_role("approver")
    notify_summary = session.verify_event_notification(
        "query_answer", app_id, baseline=baseline, email_watch=email_watch
    )
    return (
        f"Responder '{responder}' answered query on App ID '{app_id}' ({answer_msg}). "
        f"Concerned user '{concerned_user}': {notify_summary}"
    )


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_query_answer_notification,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("initiator", "approver"),
        required_process_key="default",
    )
