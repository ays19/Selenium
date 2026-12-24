"""
CON-TC020: Pending User Update Request
Expected:
i) User should be able to login with valid credentials, but information shouldn't be updated (Login Report, Update User Profile)
ii) Should be available on "Users" list
"""
import time

import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC020"
ROUTE = cfg.USERS_ROUTE


def test_pending_user_update_request(session: c.ConfigurableSession) -> str:
    target_user = cfg.env_value("UPDATE_FLOW_USERNAME")
    target_pass = cfg.env_value("UPDATE_FLOW_PASSWORD")
    if not target_user or not target_pass:
        raise c.BlockedTest("Set UPDATE_FLOW_USERNAME and UPDATE_FLOW_PASSWORD in .env.")

    pending_val = f"PendingEdit{int(time.time()) % 10000}"

    session.login_as_role("user_maker")
    session.ensure_maker_checker_enabled()
    session.open_route(ROUTE)
    with session.step(f"Submit pending update request for '{target_user}'"):
        session.user_page.search_table(target_user)
        session.user_page.select_row_by_text(target_user)
        session.user_page.edit_selected_user_and_submit(updated_value=pending_val)

    try:
        with session.step(f"Verify '{target_user}' remains available on Users list without pending value applied"):
            session.open_route(ROUTE)
            user_row = session.user_page.assert_user_presence(target_user, should_exist=True)
            if pending_val.casefold() in user_row.casefold():
                raise AssertionError(f"Pending update value '{pending_val}' was applied on Users list before approval!")

        session.logout()
        with session.step(f"Verify '{target_user}' can still login and pending edit is NOT applied in Login Report & My Profile"):
            session.login_page.login_expect_success(session.base_url, target_user, target_pass)
            session.user_page.verify_my_profile_state(
                session.base_url, pending_val, should_contain=False
            )
            session.user_page.verify_login_report_state(
                session.base_url, cfg.LOGIN_REPORT_ROUTE, target_user, pending_val, should_contain=False
            )
    finally:
        # Clean up temporary pending update so con021/con022 start with a clean user state
        try:
            session.login_as_role("user_checker")
            session.open_route(cfg.APPROVAL_ROUTE)
            session.user_page.search_table(target_user)
            session.user_page.select_pending_row_for(target_user, require_update=True)
            session.user_page.reject_selected_request("CON-TC020 cleanup")
        except Exception:
            pass

    return f"Pending update for '{target_user}' did not apply before approval; user remains on Users list and can login."


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_pending_user_update_request, __doc__)
