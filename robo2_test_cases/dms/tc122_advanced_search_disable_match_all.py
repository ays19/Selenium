"""
DMS-TC122
Advanced Search (Disable Match All)
1. Click on global search arrow icon
2. Select doc type
3. Give metadata
4. Disable "Match All"
5. Click on "Search"
System should show all documents which matched any meta field data. Maximum matched data should show first
"""
from datetime import datetime

import common as c

TEST_CASE_ID = "DMS-TC122"


def advanced(session: c.DmsSession) -> tuple[bool, str]:
    doc_type = c.cfg.DOC_TYPE_SEARCH_TERMS[0]
    run = datetime.now().strftime("%H%M%S")
    val_a = f"AUTO_MALL_{run}_A"
    val_b = f"AUTO_MALL_{run}_B"
    val_other = f"AUTO_MALL_{run}_X"

    # Upload 2-match doc FIRST (older) and 1-match doc SECOND (newer)
    # so default newest-first ordering cannot mask broken maximum-match ranking.
    doc_two = datetime.now().strftime("AUTO_TWO_%H%M%S%f")[:21]
    session.upload.prepare_upload("pdf", doc_type)
    resolved_dt = session.upload.current_doc_type()
    pairs = session.upload.filled_values()
    if len(pairs) < 2:
        raise c.SetupError(f"Doc type '{resolved_dt}' needs >= 2 text metadata fields (got {pairs})")
    lbl1, lbl2 = pairs[0][0], pairs[1][0]
    session.upload.fill_field(lbl1, val_a)
    session.upload.fill_field(lbl2, val_b)
    session.upload.set_document_name(doc_two)
    ok_two, msg_two = session.upload.click_save_upload()
    if not ok_two:
        raise c.SetupError(f"2-match upload failed ({msg_two})")

    doc_one = datetime.now().strftime("AUTO_ONE_%H%M%S%f")[:21]
    ok_one, msg_one = session.upload.upload_with_values(
        doc_type, {lbl1: val_a, lbl2: val_other}, doc_name=doc_one
    )
    if not ok_one:
        raise c.SetupError(f"1-match upload failed ({msg_one})")

    session.explorer.open()
    session.explorer.advanced_search(
        None,
        match_all=False,
        doc_type=resolved_dt,
        extra=[(lbl1, val_a), (lbl2, val_b)],
    )
    ordered = session.explorer.advanced_search_result_names(max_pages=10)
    idx_two = next((i for i, row_txt in enumerate(ordered) if doc_two.lower() in row_txt.lower()), None)
    idx_one = next((i for i, row_txt in enumerate(ordered) if doc_one.lower() in row_txt.lower()), None)

    ok = idx_two is not None and idx_one is not None and idx_two < idx_one
    sample_hint = "" if ok else f"; first_rows={[r[:60] for r in ordered[:3]]}"
    return ok, (
        f"Match All off: 2-match '{doc_two}' at pos {idx_two}, "
        f"1-match '{doc_one}' at pos {idx_one} (rows scanned={len(ordered)}{sample_hint})"
    )


SCENARIOS = [("Match All disabled", advanced)]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()
