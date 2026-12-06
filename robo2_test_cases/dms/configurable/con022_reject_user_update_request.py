"""
CON-TC022: Reject User Update Request
Expected:
i) User should be able to login with valid credentials, but information shouldn't be updated (Login Report, Update User Profile)
ii) Should be available on "Users" list
"""
import time

import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC022"
ROUTE = cfg.APPROVAL_ROUTE


def test_reject_user_update_request(session: c.ConfigurableSession) -> str:
    target_user = cfg.env_value("UPDATE_FLOW_USERNAME")
    target_pass = cfg.env_value("UPDATE_FLOW_PASSWORD")
    if not target_user or not target_pass:
        raise c.BlockedTest("Set UPDATE_FLOW_USERNAME and UPDATE_FLOW_PASSWORD in .env.")

    rejected_val = f"RejectedEdit{int(time.time()) % 10000}"

    session.login_as_role("user_maker")
    session.open_route(cfg.USERS_ROUTE)
    with session.step(f"Maker submits update request ('{rejected_val}') for '{target_user}'"):
        session.user_page.search_table(target_user)
        session.user_page.select_row_by_text(target_user)
        session.user_page.edit_selected_user_and_submit(updated_value=rejected_val)

    session.login_as_role("user_checker")
    session.open_route(ROUTE)
    with session.step(f"Checker rejects pending update request for '{target_user}'"):
        session.user_page.search_table(target_user)
        session.user_page.select_pending_row_for(target_user, require_update=True)
        msg = session.user_page.reject_selected_request("Rejecting update request (CON-TC022)")

    with session.step(f"Verify '{target_user}' remains on Users list without rejected value"):
        session.open_route(cfg.USERS_ROUTE)
        session.user_page.assert_user_presence(target_user, should_exist=True)
        if rejected_val.casefold() in session.user_page.body_text().casefold():
            raise AssertionError(f"Rejected update value '{rejected_val}' appeared on Users list!")

    session.logout()
    with session.step(f"Verify '{target_user}' can still login without rejected update in Login Report"):
        session.login_page.login_expect_success(session.base_url, target_user, target_pass)
        session.open_route(cfg.LOGIN_REPORT_ROUTE)
        if rejected_val.casefold() in session.user_page.body_text().casefold():
            raise AssertionError(f"Rejected update value '{rejected_val}' appeared in Login Report!")

    return f"Rejected update ('{rejected_val}') for '{target_user}' was not applied; login verified. Msg: '{msg}'."


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_reject_user_update_request, __doc__)
