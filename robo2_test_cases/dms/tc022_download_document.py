"""
DMS-TC022
Download Document
1. Open a document
2. Click on "download"
Document should be downloaded
"""
import os

import common as c

TEST_CASE_ID = "DMS-TC022"


def download_document(session: c.DmsSession) -> tuple[bool, str]:
    session.new_document()
    file_name = session.document.download_current()
    if not file_name:
        return False, "no file was downloaded after clicking Download"
    full_path = os.path.join(str(c.cfg.active_download_dir()), file_name)
    session.upload._local_temp_files.append(full_path)
    size = os.path.getsize(full_path) if os.path.isfile(full_path) else 0
    is_pdf = False
    if size > 0 and os.path.isfile(full_path):
        with open(full_path, "rb") as fh:
            is_pdf = fh.read(4) == b"%PDF"
    if size <= 0 or not file_name.lower().endswith(".pdf") or not is_pdf:
        return False, f"unexpected downloaded file '{file_name}' ({size} bytes, is_pdf={is_pdf})"
    return True, f"Document downloaded: {file_name} ({size} bytes, valid PDF)"


SCENARIOS = [("Download", download_document)]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()
