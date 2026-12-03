"""
DMS-TC011
Multiple Doc Upload Together (Document Merge)
1. Go to https://ecmv6.robo2mation.com/dms/document/upload/standard_upload/filesave/pendingmetalist/
2. Attach 2 or more documents (image, or pdf) of similar type together
3. Click on "Save" button
Only PDF documents should be merged
"""
from datetime import datetime
import os
import re

import common as c

TEST_CASE_ID = "DMS-TC011"


def _count_pdf_pages(path: str) -> int:
    """Count PDF pages using raw PDF object markers (no third-party PDF library required)."""
    with open(path, "rb") as f:
        data = f.read()
    # Count individual /Type /Page objects (excluding /Type /Pages)
    return len(re.findall(rb"/Type\s*/Page(?!s)\b", data))


def merge_pdfs(session: c.DmsSession) -> tuple[bool, str]:
    """Scenario 1: Attach and select 2 PDFs together, fill metadata, upload, and verify merged PDF."""
    paths = session.upload.pick_sample_files(["pdf"], 2)
    if not paths:
        sample = session.upload.find_sample_file("pdf")
        if not sample:
            return False, "need a PDF file in test_files"
        paths = [sample[1], sample[1]]

    src_pages = sum(max(1, _count_pdf_pages(p)) for p in paths)
    pending_names = session.upload.attach_and_get_pending_names(paths)
    session.upload.select_pending_files(pending_names)
    if session.upload.selected_count() != 2:
        return False, f"expected 2 selected PDFs, got {session.upload.selected_count()}"

    session.upload.fill_metadata_form()
    if session.upload.has_visible_checker():
        raise c.SetupError(
            f"Doc type '{session.upload.current_doc_type()}' has Maker-Checker enabled; configure a non-checker DOC_TYPE"
        )
    merged_name = datetime.now().strftime("AUTO_MERGE_%H%M%S%f")[:21]
    session.upload.set_document_name(merged_name)

    ok, message = session.upload.click_save_upload()
    if not ok:
        return False, message

    main_tab = session.driver.current_window_handle
    session.explorer.open_document(merged_name)
    downloaded = session.document.download_current()
    session.document.close_extra_tabs(main_tab)
    if not downloaded:
        return False, f"Merged upload showed '{message}', but merged PDF '{merged_name}' could not be downloaded"

    dl_path = os.path.join(str(c.cfg.active_download_dir()), downloaded)
    merged_pages = _count_pdf_pages(dl_path) if os.path.isfile(dl_path) else 0
    try:
        os.remove(dl_path)
    except OSError:
        pass

    names = " + ".join(os.path.basename(p) for p in paths)
    if merged_pages < max(2, src_pages):
        return False, (
            f"{names} uploaded as '{merged_name}', but downloaded PDF has {merged_pages} page(s) "
            f"(expected >= {max(2, src_pages)} merged pages)"
        )
    return True, f"{names} merged into '{merged_name}' ({merged_pages} pages verified): {message}"


def images_not_merged(session: c.DmsSession) -> tuple[bool, str]:
    """Scenario 2: Two images must not be selectable together."""
    sample = session.upload.find_sample_file("png") or session.upload.find_sample_file("jpg") or session.upload.find_sample_file("jpeg")
    if not sample:
        return False, "need an image file (png, jpg or jpeg) in test_files"

    pending_names = session.upload.attach_and_get_pending_names([sample[1], sample[1]])
    session.upload.open_pending_list()
    session.upload.clear_selected_files()
    if not session.upload.click_pending_icon(pending_names[0]):
        raise c.SetupError(f"could not select first image '{pending_names[0]}'")
    session.upload.wait.until(lambda _d: session.upload.selected_count() == 1)

    ok, said = session.upload.message_after(lambda: session.upload.click_pending_icon(pending_names[1]))
    count = session.upload.selected_count()
    session.upload.clear_selected_files()

    if not ok and count == 1:
        return True, f"only 1 image accepted; page rejected 2nd image: {said}"
    return False, f"expected rejection with 1 selected image; got ok={ok}, count={count}, message='{said}'"


SCENARIOS = [
    ("PDFs together", merge_pdfs),
    ("Images together", images_not_merged),
]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()
