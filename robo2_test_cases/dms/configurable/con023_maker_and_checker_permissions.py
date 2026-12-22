"""
CON-TC023: User with both "Maker & Checker" Permissions
Expected: Should be able to send User Approval Requests & approve/reject request.
"""
import time

import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC023"
ROUTE = cfg.APPROVAL_ROUTE


def test_maker_and_checker_permissions(session: c.ConfigurableSession) -> str:
    ts = int(time.time()) % 100000
    temp_user = f"qa_mc_{ts}"

    session.login_as_role("maker_checker")
    session.open_route(ROUTE)

    with session.step(f"Create user approval request '{temp_user}' as Maker & Checker"):
        create_msg = session.user_page.create_user_request(
            temp_user, "QaTest@1234", f"{temp_user}@example.com"
        )

    session.open_route(ROUTE)
    with session.step(f"Verify both Approve & Reject actions are exposed and process '{temp_user}'"):
        session.user_page.search_table(temp_user, verify_matches=True)
        session.user_page.select_pending_row_for(temp_user)
        session.user_page.assert_row_actions_present(["Approve User", "Reject User"])
        action_msg = session.user_page.reject_selected_request("Maker+Checker verification (CON-TC023)")
        session.user_page.verify_approval_row_status(temp_user, "Rejected")

    return (
        f"Maker & Checker user created ('{create_msg}'), verified Approve/Reject actions, "
        f"and rejected ('{action_msg}') request '{temp_user}'."
    )


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_maker_and_checker_permissions, __doc__)
