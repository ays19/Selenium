"""
DMS-TC049
Document Watermark
1. Go to https://ecmv6.robo2mation.com/dms/document/upload/standard_upload/filesave/pendingmetalist/
2. Select a document type
3. Attach a pdf doc
4. Click on "Watermark File" field
5. Select a single watermark doc
6. Click on "Attach"
Document should be watermarked with proper confirmation message
"""
from datetime import datetime
import hashlib
import os
import re
import zlib

import common as c

TEST_CASE_ID = "DMS-TC049"


def _inspect_pdf(path: str, needle: str) -> dict:
    """Inspect a PDF using stdlib only (no third-party PDF library required)."""
    with open(path, "rb") as f:
        data = f.read()

    needle_bytes = needle.lower().encode("latin-1", errors="ignore")
    text_found = needle_bytes in data.lower()
    if not text_found:
        for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
            try:
                inflated = zlib.decompress(m.group(1))
            except Exception:
                continue
            if needle_bytes in inflated.lower():
                text_found = True
                break

    return {
        "is_pdf": data.startswith(b"%PDF"),
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "xobjects": len(re.findall(rb"/Subtype\s*/(?:Image|Form)\b", data)),
        "text_found": text_found,
    }


def watermark_document(session: c.DmsSession) -> tuple[bool, str]:
    sample = session.upload.find_sample_file("pdf")
    if not sample:
        raise c.SetupError(f"sample .pdf file missing from {c.cfg.SAMPLE_DIR}")

    session.upload.prepare_upload("pdf")
    # Hash the EXACT unique_copy uploaded (not unmodified sample[1]) so unique_copy's trailer cannot false-pass SHA-256!
    uploaded_src = session.upload.last_uploaded_copy_path or sample[1]
    src_info = _inspect_pdf(uploaded_src, "")

    wm_text = datetime.now().strftime("AUTO_WM_%H%M%S")
    ok, wm_msg = session.upload.create_text_watermark(wm_text)
    if not ok:
        raise c.SetupError(f"could not create watermark ({wm_msg})")

    selected = session.upload.attach_watermark_from_library(wm_text)
    if not selected or wm_text.lower() not in selected.lower():
        return False, f"watermark '{wm_text}' was not attached (selected label: '{selected}')"

    doc_name = datetime.now().strftime("AUTO_WMDOC_%H%M%S")
    session.upload.set_document_name(doc_name)
    ok, upload_msg = session.upload.click_save_upload()
    if not ok:
        return False, upload_msg

    main_tab = session.driver.current_window_handle
    dl_path = ""
    try:
        session.explorer.open_document(doc_name)
        downloaded = session.document.download_current()
        if not downloaded:
            return False, (
                f"Watermark '{selected}' attached and '{doc_name}' uploaded ({upload_msg}), "
                "but the uploaded PDF could not be downloaded to verify watermarking"
            )
        dl_path = os.path.join(str(c.cfg.active_download_dir()), downloaded)
        if not os.path.isfile(dl_path):
            return False, f"Downloaded file '{downloaded}' missing on disk"
        dl_info = _inspect_pdf(dl_path, wm_text)
    finally:
        session.document.close_extra_tabs(main_tab)
        if dl_path and os.path.isfile(dl_path):
            try:
                os.remove(dl_path)
            except OSError:
                pass

    if not dl_info["is_pdf"] or dl_info["size"] <= 0:
        return False, f"Downloaded document '{downloaded}' is not a valid PDF ({dl_info['size']} bytes)"

    # Confirm the server actually stamped/transformed the PDF rather than serving the untouched original.
    pdf_modified = dl_info["sha256"] != src_info["sha256"]
    watermark_evidence = (
        "text stream verified"
        if dl_info["text_found"]
        else f"XObjects {src_info['xobjects']}->{dl_info['xobjects']}, size {src_info['size']}->{dl_info['size']}B"
    )
    if not pdf_modified:
        return False, (
            f"Watermark '{selected}' selected and upload confirmed ('{' '.join(upload_msg.split())}'), "
            f"but downloaded PDF '{downloaded}' is byte-identical to the un-watermarked source PDF"
        )

    return True, (
        f"Watermark '{selected}' attached; '{doc_name}' uploaded ({' '.join(upload_msg.split())}); "
        f"downloaded PDF verified modified ({watermark_evidence})"
    )


SCENARIOS = [("Document watermark", watermark_document)]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()
