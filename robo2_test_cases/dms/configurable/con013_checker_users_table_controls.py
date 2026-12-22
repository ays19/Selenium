"""
CON-TC013: User Checker - Users List Sort, Search, Toggle & Download
Expected: Sort, Search, Toggle & Download should work properly.
"""
import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC013"
ROUTE = cfg.USERS_ROUTE


def test_checker_users_table_controls(session: c.ConfigurableSession) -> str:
    session.login_as_role("user_checker")
    session.open_route(ROUTE)

    with session.step("Verify Sort on multi-row Users list"):
        sorted_col = session.user_page.sort_first_sortable_column()

    with session.step("Verify Search filters Users list to matching rows only"):
        term = session.user_page.discover_searchable_term()
        matched_rows = session.user_page.search_table(term, verify_matches=True)
        session.user_page.clear_search()

    with session.step("Verify Column Toggle hides and restores column"):
        toggled_col = session.user_page.test_column_toggle()

    with session.step("Verify Download actions (Copy, CSV, Excel)"):
        copy_res = session.user_page.download_export("Copy", session.download_dir)
        csv_res = session.user_page.download_export("CSV", session.download_dir)
        xls_res = session.user_page.download_export("Excel", session.download_dir)

    return (
        f"Checker Users table Sort ('{sorted_col}'), Search ('{term}' -> {len(matched_rows)} row(s)), "
        f"Toggle ('{toggled_col}'), and Download ({copy_res}, {csv_res}, {xls_res}) verified."
    )


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_checker_users_table_controls, __doc__)
