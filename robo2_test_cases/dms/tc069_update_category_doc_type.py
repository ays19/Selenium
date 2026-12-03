"""
DMS-TC069
Update Category/Doc Type
1. Go to https://ecmv6.robo2mation.com/dms/document/root
2. Select a category/doc-type
3. Update category/doc-type name with unique value
4. Click on "Save" button
Category/doc-type should be updated with confirmation message
"""
import os

import common as c

TEST_CASE_ID = "DMS-TC069"


def update_category(session: c.DmsSession) -> tuple[bool, str]:
    # Prefer a disposable AUTO_* category so real QA data is never mutated; honor explicit env if provided
    configured = os.getenv("CATEGORY_TO_UPDATE", "").strip()
    disposable = not bool(configured)
    category = configured if configured else session.categorization.new_category()
    new_name = category + "_UPD"
    if len(new_name) > 50:
        raise c.SetupError(f"'{new_name}' is longer than 50 characters, use a shorter category name")

    ok, message = session.categorization.rename_item(category, new_name)
    if not ok:
        return False, message

    if disposable:
        return True, f"{message} ({category} -> {new_name})"

    try:
        restored, note = session.categorization.rename_item(new_name, category)
    except Exception as error:
        restored, note = False, str(error)
    if not restored:
        return False, f"{message} ({category} -> {new_name}), BUT original name could NOT be restored ({note})"
    return True, f"{message} ({category} -> {new_name}). Original name restored"


SCENARIOS = [("Update category", update_category)]


def main() -> None:
    c.run_dms_test(
        TEST_CASE_ID,
        SCENARIOS,
        doc=__doc__,
    )


if __name__ == "__main__":
    main()
