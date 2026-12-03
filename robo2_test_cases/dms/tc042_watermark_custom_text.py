"""
DMS-TC042
Watermark (Custom Text)
1. Go to https://ecmv6.robo2mation.com/dms/document/upload/standard_upload/filesave/pendingmetalist/
2. Select a document type
3. Click on "Watermark File" field
4. Go to "Custom Text"
5. Type watermark text (max: 20 character)
6. Click on "Create"
Watermark should be created with proper confirmation message.
"""
from datetime import datetime

import common as c

TEST_CASE_ID = "DMS-TC042"


def custom_text(session: c.DmsSession) -> tuple[bool, str]:
    session.upload.open_watermark_context()
    text = datetime.now().strftime("AUTO_WM_%H%M%S")  # max 20 characters
    ok, message = session.upload.create_text_watermark(text)
    if not ok:
        return False, message
    if not session.upload.is_watermark_in_library(text):
        return False, f"Created watermark '{text}' did not appear in library ({message})"
    return True, f"{message} ('{text}' verified in watermark library)"


SCENARIOS = [("Custom text watermark", custom_text)]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()
