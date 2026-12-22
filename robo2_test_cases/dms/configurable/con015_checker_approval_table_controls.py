"""
CON-TC015: User Checker - User Approval Requests Sort, Search, Toggle, Filter & Download
Expected: Sort, Search, Toggle, Filter & Download should work properly.
"""
import common as c
import configurable_config as cfg

TEST_CASE_ID = "CON-TC015"
ROUTE = cfg.APPROVAL_ROUTE


def test_checker_approval_table_controls(session: c.ConfigurableSession) -> str:
    session.login_as_role("user_checker")
    session.open_route(ROUTE)

    with session.step("Verify Sort on User Approval Requests"):
        sorted_col = session.user_page.sort_first_sortable_column()

    with session.step("Verify Search filters User Approval Requests to matching rows"):
        term = session.user_page.discover_searchable_term()
        matched_rows = session.user_page.search_table(term, verify_matches=True)
        session.user_page.clear_search()

    with session.step("Verify Column Toggle hides and restores column"):
        toggled_col = session.user_page.test_column_toggle()

    with session.step("Verify Filter drawer applies a real filter and filters rows"):
        filter_desc = session.user_page.apply_approval_filter()

    with session.step("Verify Download actions (Copy, CSV, Excel)"):
        copy_res = session.user_page.download_export("Copy", session.download_dir)
        csv_res = session.user_page.download_export("CSV", session.download_dir)
        xls_res = session.user_page.download_export("Excel", session.download_dir)

    return (
        f"Checker Approval Requests Sort ('{sorted_col}'), Search ('{term}' -> {len(matched_rows)} row(s)), "
        f"Toggle ('{toggled_col}'), Filter ({filter_desc}), and Download ({copy_res}, {csv_res}, {xls_res}) verified."
    )


if __name__ == "__main__":
    c.run_configurable_test(TEST_CASE_ID, ROUTE, test_checker_approval_table_controls, __doc__)
