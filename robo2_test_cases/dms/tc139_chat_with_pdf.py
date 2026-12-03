"""
DMS-TC139
Chat with PDF
1. Upload a pdf file
2. Go to document details/full view page
3. Ask something
AI should provide proper response
"""
import os

import common as c

TEST_CASE_ID = "DMS-TC139"
QUESTION = "What is this document about?"


def chat(session: c.DmsSession) -> tuple[bool, str]:
    main_tab = session.driver.current_window_handle
    doc_type = (os.getenv("OCR_DOC_TYPE") or "").strip() or "/1 FC Test updated/OCR Test/"
    ocr_timeout = c.cfg.env_int("OCR_TIMEOUT", 65)
    info = session.upload_document("pdf", doc_type=doc_type)

    try:
        session.explorer.open_document(info["name"])
        # Ensure PDF text extraction/OCR has completed before querying Effy AI (if OCR status is shown)
        if session.document.read_ocr_status():
            ok_ocr, ocr_msg = session.document.wait_for_ocr_status(timeout_seconds=ocr_timeout)
            if not ok_ocr:
                return False, f"PDF OCR not ready before AI chat ({ocr_msg})"
        return session.document.ask_effy_chat(QUESTION, timeout_seconds=60)
    finally:
        session.document.close_extra_tabs(main_tab)


SCENARIOS = [("Chat with PDF", chat)]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()
