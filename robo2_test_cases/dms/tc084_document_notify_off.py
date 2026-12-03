"""
DMS-TC084
Document Notify Off
1. Go to https://ecmv6.robo2mation.com/dms/document/root
2. Select a doc-type
3. Click on "Notify Off" button
4. Select one or  multiple groups in "Owner Groups" field
5. Click on "Save" button
1. Selected Owner group members should not get system notification when document (including version document) is downloaded by any of the access group or owner group users.
"""
import common as c

TEST_CASE_ID = "DMS-TC084"


def notify_off(session: c.DmsSession) -> tuple[bool, str]:
    name = session.categorization.new_doc_type()

    try:
        ok_on, msg_on = session.categorization.toggle_notify(name, "on")
    except Exception as exc:
        raise c.SetupError(f"could not turn notify on ({c.short(exc)})") from exc
    if not ok_on or session.categorization.notify_state(name) is not True:
        raise c.SetupError(f"notify did not turn on ({msg_on})")

    ok, message = session.categorization.toggle_notify(name, "off")
    state = session.categorization.notify_state(name)
    off = state is False
    passed = bool(ok) and off
    return passed, f"{message} ({name}). Notify state={state!r}"


SCENARIOS = [("Notify off", notify_off)]


def main() -> None:
    c.run_dms_test(TEST_CASE_ID, SCENARIOS, doc=__doc__)


if __name__ == "__main__":
    main()
