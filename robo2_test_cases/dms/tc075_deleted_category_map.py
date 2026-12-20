"""
DMS-TC075
Deleted Category Map
1. Go to https://ecmv6.robo2mation.com/dms/document/deleted-root
2. Select a category
3. Click on "See Map"
Selected categories map will be shown
"""
from datetime import datetime

from selenium.webdriver.common.by import By

import common as c

TEST_CASE_ID = "DMS-TC075"


def _first_existing_deleted_category(session: c.DmsSession) -> str | None:
    """Return the first existing deleted category name on /deleted-root without mutating data."""
    session.categorization.open_deleted_root()
    rows = session.driver.find_elements(By.XPATH, "//tr[@data-type='cat']")
    for row in rows:
        if not row.is_displayed():
            continue
        cells = row.find_elements(By.TAG_NAME, "td")
        if cells and cells[0].text.strip():
            return cells[0].text.strip()
    return None


def see_map(session: c.DmsSession) -> tuple[bool, str]:
    name = _first_existing_deleted_category(session)
    reused = bool(name)
    if not name:
        name = datetime.now().strftime("AUTO_CAT_%H%M%S")
        ok, message = session.categorization.create_category(name, "category")
        if not ok:
            raise c.SetupError(f"category could not be created ({message})")
        ok, message = session.categorization.delete_category(name)
        if not ok:
            raise c.SetupError(f"could not delete the category ({message})")

    ok, msg = session.categorization.see_deleted_map(name)
    suffix = " (reused existing deleted category)" if reused else " (created disposable category)"
    return ok, msg + suffix


SCENARIOS = [("See map", see_map)]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()