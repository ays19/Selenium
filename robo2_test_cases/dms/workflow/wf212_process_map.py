"""
WF-TC212: Process Map
1. Go to application page (inbox, draft,….completed)
2. Select an application
3. Click on "Summary" icon or click on "Application ID"
4. Go to "Process Map" tab
Expected:
1. Non permitted user can only see his/her participated tasks eForm history
2. Admin or permitted user can see all users all tasks eForm history
"""
import common as c

TEST_CASE_ID = "WF-TC212"
ROUTE = c.cfg.ROUTE_INBOX
FEATURE = "Process Map"


def test_process_map(session: c.WorkflowSession) -> str:
    res = session.verify_summary_tab_role_scope(
        "Process Map",
        admin_role="approver",
        non_permitted_role="no_search_user",
        queue_keys=("participated", "inbox"),
    )
    found = res["admin_found"]
    msg = (
        f"Admin '{res['admin_user']}' opened Process Map of App ID '{found['app_id']}' ({found['queue']}): "
        f"{len(found['items'])} row(s) of eForm history shown."
    )
    np = res.get("non_permitted")
    if np and np.get("app_id"):
        scope_note = "same App ID" if np.get("same_app") else f"App ID '{np['app_id']}'"
        msg += (
            f" Non-permitted user '{np['user']}' saw {np['count']} own participated row(s) "
            f"on {scope_note} ({np['queue']})."
        )
    return msg


if __name__ == "__main__":
    c.run_workflow_test(
        TEST_CASE_ID,
        test_process_map,
        route=ROUTE,
        doc=__doc__,
        feature=FEATURE,
        required_roles=("approver",),
    )
