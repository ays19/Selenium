"""
CON-TC001: Admin - Users / User Approval Request
1. Login as User with "Admin" role
2. Go to /admin/user/role_list (and Users / User Approval Requests)
Expected:
i) Should see "Users" & "User Approval Requests" list
ii) Should be able to send User Approval Requests & approve/reject user creation/update request
iii) Search, sort & download should work accordingly
"""
from datetime import datetime

import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC001"
ROUTE = cfg.ROLE_LIST_ROUTE


def test_admin_user_approval_requests(session: c.ConfigurableSession) -> str:
    session.login_as_role("admin")
    session.open_route(ROUTE)
    with session.step("Verify Users & User Approval Requests panels are visible"):
        session.user_page.assert_panels_visible(session.base_url, cfg.APPROVAL_ROUTE)

    ts = datetime.now().strftime("%m%d%H%M%S")
    temp_user = f"con001_{ts}"
    session.open_route(cfg.APPROVAL_ROUTE)
    with session.step(f"Verify Admin can send and reject User Creation Request ('{temp_user}')"):
        create_msg = session.user_page.create_user_request(
            temp_user, "QaTest@1234", f"{temp_user}@example.com", first_name="Con001", last_name=f"Adm{ts}"
        )
        if "user-creation-requests" not in session.driver.current_url.casefold():
            session.open_route(cfg.APPROVAL_ROUTE)
        session.user_page.search_table(temp_user, verify_matches=True)
        session.user_page.select_pending_row_for(temp_user)
        action_msg = session.user_page.reject_selected_request("Admin creation-request check (CON-TC001)")
        session.user_page.verify_approval_row_status(temp_user, "Rejected")

    update_note = ""
    target_approved = cfg.env_value("APPROVED_USER_USERNAME", "") or cfg.env_value("UPDATE_FLOW_USERNAME", "")
    if target_approved:
        session.open_route(cfg.USERS_ROUTE)
        with session.step(f"Verify Admin can send and process User Update Request for '{target_approved}'"):
            session.user_page.search_table(target_approved, verify_matches=True)
            session.user_page.select_row_by_text(target_approved)
            session.user_page.edit_selected_user_and_submit(updated_value=f"AdmChk{ts[-4:]}")
            session.open_route(cfg.APPROVAL_ROUTE)
            session.user_page.search_table(target_approved)
            session.user_page.select_pending_row_for(target_approved, require_update=True)
            upd_msg = session.user_page.reject_selected_request("Admin update-request check (CON-TC001)")
            update_note = f"; update request processed ('{upd_msg}')"

    session.open_route(cfg.USERS_ROUTE)
    with session.step("Verify Sort, Search, and Download on Users list"):
        sorted_col = session.user_page.sort_first_sortable_column()
        term = session.user_page.discover_searchable_term()
        session.user_page.search_table(term, verify_matches=True)
        session.user_page.clear_search()
        csv_file = session.user_page.download_export("CSV", session.download_dir)
        xls_file = session.user_page.download_export("Excel", session.download_dir)

    return (
        f"Admin verified panels, created ('{create_msg}') & rejected ('{action_msg}') request '{temp_user}'"
        f"{update_note}; Users sort ('{sorted_col}'), search ('{term}'), and export ({csv_file}, {xls_file}) verified."
    )


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_admin_user_approval_requests, __doc__)
