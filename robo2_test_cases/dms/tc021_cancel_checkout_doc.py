"""
DMS-TC021
Cancel Checkout Doc
1. Open a document that is checked-out
2. Click on "cancel check out"
3. Click on "Yes" button
1. Document should be checked in with proper confirmation message.
2. Check-out icon shouldn't show in explorer view for admin & the user whom do the check out.
3. After Cancel Checked-out document should be available in explorer view for other permitted general user.
"""
import common as c

TEST_CASE_ID = "DMS-TC021"


def cancel_check_out(session: c.DmsSession) -> tuple[bool, str]:
    main_tab = session.driver.current_window_handle
    info = session.new_document()
    name = info["name"]

    ok, message = session.document.check_out()
    if not ok:
        raise c.SetupError(f"could not check out the test document ({message})")

    # Document View already reloaded on the same tab after check_out(); cancel directly
    ok, message = session.document.cancel_check_out()
    if not ok:
        return False, message
    session.document.close_extra_tabs(main_tab)

    still_listed = session.document.is_in_checked_out_list(name, timeout=3)
    icons = session.explorer.explorer_doc_icons(info["doc_type"], name)
    other_visible = True
    other_note = "skipped (no distinct general user in .env)"
    has_distinct_other = (
        bool(c.cfg.OTHER_USERNAME and c.cfg.OTHER_PASSWORD)
        and c.cfg.OTHER_USERNAME.strip().lower() != (c.cfg.USERNAME or "").strip().lower()
    )
    if has_distinct_other:
        other_visible = session.as_other_user(
            lambda: session.explorer.explorer_has(info["doc_type"], name, expect_present=True)
        )
        other_note = "yes" if other_visible else "NO (missing from general user Explorer)"

    passed = (not still_listed) and icons["found"] and (not icons["locked"]) and other_visible
    return passed, (
        f"{message}. Removed from Checked Out Documents: {'yes' if not still_listed else 'NO'}. "
        f"Explorer checkout lock icon absent: {'yes' if not icons['locked'] else 'NO'}. "
        f"Available for general user Explorer: {other_note}"
    )


SCENARIOS = [("Cancel check-out", cancel_check_out)]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()
