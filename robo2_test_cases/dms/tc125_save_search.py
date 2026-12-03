"""
DMS-TC125
Save Search
1. Click on global search arrow icon
2. Select doc type
3. Give metadata
4. Click on "Save Search"
5. Give a search name & click on "Save"
An advanced search result should be saved
"""
from datetime import datetime

from selenium.webdriver.common.by import By

import common as c

TEST_CASE_ID = "DMS-TC125"


def saving(session: c.DmsSession) -> tuple[bool, str]:
    # No document upload needed: select doc-type directly in Advanced Search and enter a metadata value
    doc_type = c.cfg.DOC_TYPE_SEARCH_TERMS[0]
    run_id = datetime.now().strftime("%H%M%S")
    search_name = f"AUTO_SEARCH_{run_id}"

    session.explorer.free_saved_search_slot()
    session.explorer.open()
    session.explorer.advanced_search(None, doc_type=doc_type, submit=False)

    meta_inputs = [
        el for el in session.driver.find_elements(
            By.CSS_SELECTOR, "#dms_search_form .meta-data-wrap input[type='text'], #dms_search_form .meta-data-wrap textarea"
        )
        if el.is_displayed() and el.is_enabled() and "date" not in (el.get_attribute("id") or "").lower()
    ]
    if meta_inputs:
        meta_inputs[0].clear()
        meta_inputs[0].send_keys(f"AUTO_VAL_{run_id}")
    else:
        docname = session.driver.find_element(By.ID, "docname")
        docname.clear()
        docname.send_keys(f"AUTO_DOC_{run_id}")

    def _action():
        session.explorer.click(session.driver.find_element(By.ID, "save_search_name"))
        name_box = session.explorer.wait.until(lambda _d: session.explorer.modal_text_input())
        name_box.send_keys(search_name)
        session.explorer.click_label("save")

    ok, message = session.explorer.message_after(_action)
    if ok:
        session.explorer._created_saved_searches.append(search_name)
    if not ok:
        return False, f"{message} ({search_name})"
    listed = session.explorer.is_saved_search_listed(search_name)
    return listed, f"{message} ({search_name}, listed in Saved Search List={'yes' if listed else 'NO'})"


SCENARIOS = [("Save search", saving)]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()
