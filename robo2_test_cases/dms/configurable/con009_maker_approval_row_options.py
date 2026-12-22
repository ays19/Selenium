"""
CON-TC009: User Maker - User Approval Requests Row Options
Expected: By selecting user 2 options should be available: "Edit User", "User Summary"
"""
from datetime import datetime

import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC009"
ROUTE = cfg.APPROVAL_ROUTE
EXPECTED_ACTIONS = ["Edit User", "User Summary"]
FORBIDDEN_CHECKER_ACTIONS = ["Approve User", "Reject User"]


def test_maker_approval_row_options(session: c.ConfigurableSession) -> str:
    session.login_as_role("user_maker")
    session.open_route(ROUTE)

    created_temp = ""
    try:
        with session.step("Select a Pending row in User Approval Requests and verify 2 Maker options"):
            try:
                session.user_page.select_pending_row_for("")
            except LookupError:
                ts = datetime.now().strftime("%m%d%H%M%S")
                created_temp = f"con009_{ts}"
                session.user_page.create_user_request(
                    created_temp, "QaTest@1234", f"{created_temp}@example.com", first_name="Con009", last_name=f"Opt{ts}"
                )
                if "user-creation-requests" not in session.driver.current_url.casefold():
                    session.open_route(ROUTE)
                session.user_page.search_table(created_temp)
                session.user_page.select_pending_row_for(created_temp)

            found = session.user_page.assert_row_actions_present(EXPECTED_ACTIONS)
            session.user_page.assert_row_actions_absent(FORBIDDEN_CHECKER_ACTIONS)
    finally:
        if created_temp:
            session.cleanup_pending_request(created_temp, reason="CON-TC009 cleanup")

    return (
        f"User Maker verified Approval Request row options ({found}) "
        f"and confirmed Checker-only actions {FORBIDDEN_CHECKER_ACTIONS} are hidden."
    )


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_maker_approval_row_options, __doc__)
