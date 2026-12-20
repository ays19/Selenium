"""
DMS-TC078
Deleted Category Full Path
1. Go to https://ecmv6.robo2mation.com/dms/document/deleted-root
Categories/Doc-type full path should be shown
"""
from selenium.webdriver.common.by import By

import common as c

TEST_CASE_ID = "DMS-TC078"


def _read_existing_deleted_paths(session: c.DmsSession) -> list[tuple[str, str]]:
    """Read (name, full_path) pairs from existing rows on /deleted-root."""
    session.categorization.open_deleted_root()
    pairs: list[tuple[str, str]] = []
    for row in session.driver.find_elements(By.XPATH, "//tr[contains(@class,'clickie')]"):
        if not row.is_displayed():
            continue
        cells = row.find_elements(By.TAG_NAME, "td")
        if len(cells) >= 2:
            item_name = cells[0].text.strip()
            item_path = cells[-1].text.strip()
            if item_name:
                pairs.append((item_name, item_path))
    return pairs


def full_path(session: c.DmsSession) -> tuple[bool, str]:
    existing = _read_existing_deleted_paths(session)
    if existing:
        # Prefer verifying a nested multi-segment path when present, and ensure no row has an empty/invalid path
        invalid = [
            (n, p)
            for n, p in existing
            if not p or "/" not in p or n.lower() not in p.lower()
        ]
        if invalid:
            return False, f"{len(invalid)}/{len(existing)} deleted row(s) had invalid full path: {invalid[:3]}"
        sample_name, sample_path = max(existing, key=lambda x: x[1].count("/"))
        return True, (
            f"Verified valid full path on all {len(existing)} deleted row(s) "
            f"(e.g. '{sample_name}' -> '{sample_path}')"
        )

    # Fallback only if /deleted-root is completely empty
    name = session.categorization.new_doc_type()
    ok, message = session.categorization.delete_category(name)
    if not ok:
        raise c.SetupError(f"could not delete the doc-type ({message})")

    path = session.categorization.get_deleted_full_path(name)
    expected = session.categorization.expected_full_path(name)
    if path == expected:
        return True, f"Full path of the deleted doc-type is shown as '{path}'"
    return False, f"Full path column shows '{path}', expected '{expected}'"


SCENARIOS = [("Full path", full_path)]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()
