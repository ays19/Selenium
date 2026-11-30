"""Page Object for initiating new Workflow cases and interacting with opened eForms."""
from __future__ import annotations

from pathlib import Path
import re

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait

from .base_page import BasePage, SetupError


class CaseFormPage(BasePage):
    """Encapsulates New Case initiation, eForm filling, Submit/Approve, Recheck, Reject, Draft, and Query."""

    PROCESS_LIST_TABLE_LOCATOR = (By.ID, "process_list")
    PROCESS_LIST_ROWS_LOCATOR = (By.CSS_SELECTOR, "#process_list tbody tr")
    EFORM_LOCATOR = (By.ID, "new_form")
    SUBMIT_BTN_LOCATOR = (By.ID, "_approve_")
    RECHECK_BTN_LOCATOR = (By.ID, "_recheck_")
    REJECT_BTN_LOCATOR = (By.ID, "_reject_")
    SAVE_CONTINUE_BTN_LOCATOR = (By.ID, "save_and_cont")
    DRAFT_BTN_LOCATOR = (By.ID, "save_as_draft")
    QUERY_FORM_LOCATOR = (By.ID, "add_query_form_input")
    QUERY_COMPOSE_CARD_LOCATOR = (By.ID, "query_compose_card")
    QUERY_TEXTAREA_LOCATOR = (By.ID, "query_text1")
    QUERY_USER_SELECT_LOCATOR = (By.ID, "query_user_to")
    QUERY_SEND_BTN_LOCATOR = (By.ID, "add_query_button")
    ANSWER_FORM_LOCATOR = (By.ID, "answer_form")
    ANSWER_TEXTAREA_LOCATOR = (By.ID, "answer")
    ANSWER_SUBMIT_BTN_LOCATOR = (By.ID, "answer_submit")

    EFORM_CONTAINER_LOCATOR = (
        By.CSS_SELECTOR,
        "#new_form, #eform, #eform_container, form.eform, .eform-wrapper, form",
    )
    APP_ID_TEXT_LOCATORS = (
        By.CSS_SELECTOR,
        ".app-id, #app_id, [data-app-id], .case-number, .application-id, h1, h2, h3, h4",
    )
    SLA_BADGE_LOCATORS = (
        By.CSS_SELECTOR,
        ".sla-info, .sla-timer, [class*='sla' i], [id*='sla' i], .validity-info",
    )
    SAVED_STATUS_WORDS = ("saved", "draft")
    QUERY_MODAL_LOCATOR = (
        By.CSS_SELECTOR,
        ".modal.show, .modal.in, #query_modal, #add_query_modal",
    )

    # ------------------------------------------------------------------
    # Navigation & Process Initiation
    # ------------------------------------------------------------------

    def open_new_case_page(self, base_url: str, route: str = "/workflow/case/new_case") -> None:
        base = base_url.rstrip("/")
        path = route if route.startswith("/") else f"/{route}"
        self.open_url(f"{base}{path}")
        self.assert_accessible()

    def start_process(self, process_name: str) -> None:
        if not process_name:
            raise SetupError("Process name must be provided to start a new case.")

        self.wait_for_ajax_idle()
        process_tables = self.visible_elements(*self.PROCESS_LIST_TABLE_LOCATOR)
        if process_tables:
            try:
                WebDriverWait(self.driver, 10).until(
                    lambda _d: len(self.visible_elements(*self.PROCESS_LIST_ROWS_LOCATOR)) > 0
                )
            except TimeoutException as exc:
                raise SetupError("No workflow processes loaded in #process_list.") from exc

            wanted = process_name.strip().casefold()
            matched_row = None
            for row in self.visible_elements(*self.PROCESS_LIST_ROWS_LOCATOR):
                txt = row.text.strip().casefold()
                if txt == wanted or wanted in txt:
                    matched_row = row
                    break
            if matched_row is None:
                available = [r.text.strip() for r in self.visible_elements(*self.PROCESS_LIST_ROWS_LOCATOR)[:10]]
                raise SetupError(
                    f"Process '{process_name}' not found in #process_list. Available: {available}"
                )

            self.double_click(matched_row)
            WebDriverWait(self.driver, 15).until(
                lambda _d: bool(
                    self.visible_elements(*self.EFORM_LOCATOR)
                    or self.visible_elements(*self.SUBMIT_BTN_LOCATOR)
                )
            )
            self.wait_for_page_load()
            self.wait_for_ajax_idle()
            return

        btn = self.find_by_label(process_name, slack=40)
        if btn is not None:
            self.click(btn)
            self.wait_for_page_load()
            self.wait_for_ajax_idle()
            return

        # Fallback: process selection dropdown on new_case page
        for label in ("Process", "Process Name", "Select Process"):
            field = self.find_field(label)
            if field is not None:
                self.select_option(label, process_name)
                start_btn = (
                    self.find_by_label("Start")
                    or self.find_by_label("Create")
                    or self.find_by_label("Open")
                )
                if start_btn is not None:
                    self.click(start_btn)
                self.wait_for_page_load()
                self.wait_for_ajax_idle()
                return

        raise SetupError(f"Could not find process '{process_name}' on New Case page.")

    # ------------------------------------------------------------------
    # Application ID & SLA Inspection
    # ------------------------------------------------------------------

    @staticmethod
    def parse_app_id_from_text(text: str) -> str:
        """Extract an application ID (e.g. APP-1234, #12345, or 4+ digit ID) from text."""
        if not text:
            return ""
        for pattern in (
            r"\bAPP[-_]?\d+\b",
            r"(?:app(?:lication)?\s*(?:id|no\.?|number)?\s*[:#-]?\s*)(\d{3,})",
            r"#(\d{3,})",
            r"\b\d{4,}\b",
        ):
            match = re.search(pattern, text, re.I)
            if match:
                return match.group(1) if match.lastindex else match.group(0)
        return ""

    def extract_app_id(self) -> str:
        """Extract visible Application ID from header, badges, data attributes, or URL."""
        body = self.body_text()
        explicit = re.search(r"Application\s*ID\s*:\s*([A-Za-z0-9_-]+)", body, re.I)
        if explicit:
            return explicit.group(1).strip()

        for el in self.driver.find_elements(*self.APP_ID_TEXT_LOCATORS):
            try:
                if not el.is_displayed():
                    continue
                attr = el.get_attribute("data-app-id") or ""
                if attr.strip():
                    return attr.strip()
                match = re.search(r"\b(?:APP[-_]?\d+|\d{4,})\b", el.text or "", re.I)
                if match:
                    return match.group(0)
            except StaleElementReferenceException:
                continue

        url_match = re.search(r"/(\d+)(?:/|$|\?)", self.driver.current_url)
        if url_match:
            return url_match.group(1)
        return ""

    def get_sla_info(self) -> str:
        parts = []
        for el in self.visible_elements(*self.SLA_BADGE_LOCATORS):
            txt = el.text.strip()
            if txt:
                parts.append(txt)
        if parts:
            return " | ".join(parts)
        for line in self.body_text().splitlines():
            if "sla" in line.casefold() or "due" in line.casefold() or "validity" in line.casefold():
                parts.append(line.strip())
        return " | ".join(parts[:3])

    # ------------------------------------------------------------------
    # eForm Field Operations
    # ------------------------------------------------------------------

    def fill_eform(self, field_values: dict[str, str]) -> None:
        for label, value in field_values.items():
            field = self.find_field(label)
            if field is None:
                raise SetupError(f"eForm field '{label}' was not found.")
            if field.tag_name.lower() == "select":
                self.select_option(label, value)
            else:
                self.safe_send_keys(field, value, clear=True)

    def fill_required_fields_defaults(self, tag: str = "") -> list[str]:
        """Populate visible enabled eForm inputs and bootstrap-select controls that are currently empty."""
        filled: list[str] = []
        sample_text = f"Auto {tag}".strip() if tag else "Automated Test"
        new_forms = self.visible_elements(*self.EFORM_LOCATOR)
        containers = new_forms or self.visible_elements(*self.EFORM_CONTAINER_LOCATOR)
        scope = containers[0] if new_forms else (containers[-1] if containers else None)
        inputs = (
            scope.find_elements(By.CSS_SELECTOR, "input:not([type='hidden']), textarea, select")
            if scope is not None
            else self.driver.find_elements(By.CSS_SELECTOR, "input:not([type='hidden']), textarea, select")
        )

        for elem in inputs:
            try:
                if elem.get_attribute("readonly"):
                    continue
                tag_name = elem.tag_name.lower()
                elem_id = (elem.get_attribute("id") or "").strip()
                elem_name = (elem.get_attribute("name") or "").strip()
                if elem_id == "search_text" or elem_name.startswith("init_") or elem_name == "_tasks_label_":
                    continue
                in_searchbox = self.driver.execute_script(
                    "return Boolean(arguments[0].closest('.bs-searchbox, .select2-search'));",
                    elem,
                )
                if in_searchbox:
                    continue

                if tag_name == "select":
                    select = Select(elem)
                    current = select.first_selected_option.get_attribute("value") if select.options else ""
                    if current:
                        continue
                    first_opt = next((o for o in select.options if o.get_attribute("value")), None)
                    if first_opt is None:
                        continue
                    if elem.is_displayed() and elem.is_enabled():
                        select.select_by_visible_text(first_opt.text)
                        filled.append(elem_name or elem_id or "select")
                    elif elem_id:
                        bs_btns = self.visible_elements(By.CSS_SELECTOR, f"button[data-id='{elem_id}']")
                        if bs_btns:
                            self.pick_bootstrap_select(elem_id, first_opt.text.strip())
                            filled.append(elem_name or elem_id)
                    continue

                if not elem.is_displayed() or not elem.is_enabled():
                    continue
                input_type = (elem.get_attribute("type") or "text").lower()
                if input_type in ("submit", "button", "reset", "file", "checkbox", "radio", "search"):
                    continue
                if not (elem.get_attribute("value") or "").strip():
                    descriptor = f"{elem_id} {elem_name}".lower()
                    is_numeric = input_type == "number" or any(
                        w in descriptor for w in ("age", "amount", "price", "qty", "quantity", "count")
                    )
                    val = "25" if is_numeric else sample_text
                    self.safe_send_keys(elem, val, clear=True)
                    filled.append(elem_name or elem_id or input_type)
            except StaleElementReferenceException:
                continue
        return filled

    def read_eform_field_values(self) -> dict[str, str]:
        values: dict[str, str] = {}
        for elem in self.driver.find_elements(By.CSS_SELECTOR, "input:not([type='hidden']), textarea, select"):
            try:
                if not elem.is_displayed():
                    continue
                key = (
                    elem.get_attribute("name")
                    or elem.get_attribute("id")
                    or elem.get_attribute("placeholder")
                    or ""
                ).strip()
                if not key:
                    continue
                if elem.tag_name.lower() == "select":
                    values[key] = Select(elem).first_selected_option.text.strip()
                else:
                    values[key] = (elem.get_attribute("value") or "").strip()
            except StaleElementReferenceException:
                continue
        return values

    def upload_attachment(self, file_path: str | Path) -> None:
        self.attach_file(file_path)
        self.wait_for_ajax_idle()

    # ------------------------------------------------------------------
    # Case Lifecycle Actions
    # ------------------------------------------------------------------

    def _enter_optional_comment(self, comment: str) -> None:
        if not comment:
            return
        for label in ("Comment", "Comments", "Remarks", "Note"):
            field = self.find_field(label)
            if field is not None and field.is_displayed():
                self.safe_send_keys(field, comment, clear=True)
                return

    def _select_optional_assignee(self, assign_user: str | None) -> None:
        if not assign_user:
            return
        for label in ("Assign", "Assign To", "Next User", "User", "Approver"):
            field = self.find_field(label)
            if field is not None:
                self.select_option(label, assign_user)
                return

    def save_as_draft(self) -> tuple[bool, str]:
        def _act():
            draft_btns = self.visible_elements(*self.DRAFT_BTN_LOCATOR)
            btn = draft_btns[0] if draft_btns else (self.find_by_label("Save as Draft") or self.find_by_label("Draft"))
            if btn is None:
                raise LookupError("Could not locate 'Save as Draft' button.")
            self.click(btn)
            self.confirm_any(("yes", "ok", "save", "confirm"))

        return self.message_after(_act)

    def save_changes(self) -> tuple[bool, str]:
        def _act():
            btn = self.find_by_label("Save") or self.find_by_label("Update")
            if btn is None:
                raise LookupError("Could not locate 'Save' button on the eForm.")
            self.click(btn)
            self.confirm_any(("yes", "ok", "save", "confirm"))

        return self.message_after(_act)

    def has_saved_status(self) -> bool:
        body = self.body_text().casefold()
        return any(word in body for word in self.SAVED_STATUS_WORDS)

    def has_recheck_button(self) -> bool:
        return bool(self.visible_elements(*self.RECHECK_BTN_LOCATOR)) or self.find_by_label("Recheck") is not None

    def has_reject_button(self) -> bool:
        return bool(self.visible_elements(*self.REJECT_BTN_LOCATOR)) or self.find_by_label("Reject") is not None

    def has_approve_button(self) -> bool:
        if self.visible_elements(*self.SUBMIT_BTN_LOCATOR):
            return True
        if not self.visible_elements(*self.EFORM_LOCATOR):
            return False
        return any(
            self.find_by_label(lbl) is not None
            for lbl in ("Approve", "Submit/Approve", "Submit", "Complete")
        )

    def _submit_action_and_wait(
        self,
        btn: WebElement,
        confirm_labels: tuple[str, ...],
        fallback_msg: str,
        timeout: int = 25,
    ) -> tuple[bool, str]:
        had_new_form = bool(self.visible_elements(*self.EFORM_LOCATOR))
        boxes_before = {txt for _, _, txt in self._visible_message_boxes()}
        try:
            self.driver.execute_script("""
                sessionStorage.removeItem('__last_notify_msg');
                sessionStorage.removeItem('__last_notify_type');
                if (typeof window.notify === 'function' && !window.__notify_wrapped_wf) {
                    var orig = window.__notify_orig || window.notify;
                    window.__notify_orig = orig;
                    window.notify = function(title, message, from, type) {
                        var full = [title, message].filter(Boolean).join(' ').trim();
                        if (full) {
                            sessionStorage.setItem('__last_notify_msg', full);
                            sessionStorage.setItem('__last_notify_type', String(type || '').toLowerCase());
                        }
                        return orig.apply(this, arguments);
                    };
                    window.__notify_wrapped_wf = true;
                }
            """)
        except Exception:
            pass

        self.click(btn)
        self.confirm_any(confirm_labels)

        def _poll_submit(d):
            for modal in d.find_elements(By.CSS_SELECTOR, ".swal2-modal, .swal2-popup"):
                try:
                    if not modal.is_displayed() or not self._is_swal_prompt(modal):
                        continue
                    modal_txt = (modal.text or "").casefold()
                    if "upload files" in modal_txt and "dms" in modal_txt:
                        cancel_btns = [
                            b for b in modal.find_elements(By.CSS_SELECTOR, ".swal2-cancel")
                            if b.is_displayed() and b.is_enabled()
                        ]
                        if cancel_btns:
                            self.click(cancel_btns[0])
                            return None
                except StaleElementReferenceException:
                    continue

            for is_danger, is_success_cls, txt in self._visible_message_boxes(d):
                if txt in boxes_before:
                    continue
                classified = self._classify_message(txt, is_danger=is_danger, is_success_cls=is_success_cls)
                if classified is not None:
                    return classified
            try:
                saved = d.execute_script("return sessionStorage.getItem('__last_notify_msg') || '';")
                saved_type = (
                    d.execute_script("return sessionStorage.getItem('__last_notify_type') || '';") or ""
                ).lower()
            except Exception:
                saved, saved_type = "", ""
            if saved:
                classified = self._classify_message(
                    saved,
                    is_danger=saved_type in ("danger", "error", "warning"),
                    is_success_cls=saved_type == "success",
                )
                if classified is not None:
                    return classified
            if had_new_form and not self.visible_elements(*self.EFORM_LOCATOR):
                return True, fallback_msg
            return None

        ok, message = WebDriverWait(self.driver, timeout).until(_poll_submit)
        try:
            self.driver.execute_script(
                "sessionStorage.removeItem('__last_notify_msg'); sessionStorage.removeItem('__last_notify_type');"
            )
        except Exception:
            pass
        self.dismiss_result_swal()
        message = re.sub(r"<[^>]+>", " ", message)
        message = re.sub(r"^[×x]?\s*close\s*", "", " ".join(message.split()), flags=re.I)
        return ok, message

    def submit_or_approve(
        self,
        comment: str = "",
        assign_user: str | None = None,
    ) -> tuple[bool, str]:
        self._enter_optional_comment(comment)
        self._select_optional_assignee(assign_user)

        submit_btns = self.visible_elements(*self.SUBMIT_BTN_LOCATOR)
        btn = (
            submit_btns[0]
            if submit_btns
            else (
                self.find_by_label("Submit")
                or self.find_by_label("Approve")
                or self.find_by_label("Submit/Approve")
                or self.find_by_label("Complete")
            )
        )
        if btn is None:
            raise LookupError("Could not locate 'Submit' or 'Approve' button.")
        return self._submit_action_and_wait(
            btn,
            ("yes", "ok", "submit", "approve", "complete", "confirm"),
            "Application submitted successfully.",
        )

    def recheck(self, comment: str = "") -> tuple[bool, str]:
        self._enter_optional_comment(comment)

        recheck_btns = self.visible_elements(*self.RECHECK_BTN_LOCATOR)
        btn = (
            recheck_btns[0]
            if recheck_btns
            else (
                self.find_by_label("Recheck/Review")
                or self.find_by_label("Recheck")
                or self.find_by_label("Review")
            )
        )
        if btn is None:
            raise LookupError("Could not locate 'Recheck/Review' button.")
        return self._submit_action_and_wait(
            btn,
            ("yes", "ok", "recheck", "review", "confirm"),
            "Application sent for recheck successfully.",
        )

    def reject(self, comment: str = "") -> tuple[bool, str]:
        self._enter_optional_comment(comment)

        reject_btns = self.visible_elements(*self.REJECT_BTN_LOCATOR)
        btn = reject_btns[0] if reject_btns else self.find_by_label("Reject")
        if btn is None:
            raise LookupError("Could not locate 'Reject' button.")
        return self._submit_action_and_wait(
            btn,
            ("yes", "ok", "reject", "confirm"),
            "Application rejected successfully.",
        )

    # ------------------------------------------------------------------
    # Query Creation & Answer (WF-TC188 / WF-TC221 / WF-TC222)
    # ------------------------------------------------------------------

    def has_query_composer(self) -> bool:
        return bool(self.visible_elements(*self.QUERY_TEXTAREA_LOCATOR))

    def open_query_panel(self) -> WebElement | None:
        self.click_label("Query")
        self.wait_for_ajax_idle()
        try:
            return WebDriverWait(self.driver, 6).until(
                lambda _d: (self.visible_elements(*self.QUERY_MODAL_LOCATOR) or [None])[0]
            )
        except TimeoutException:
            return None

    def _send_inline_query(self, query_text: str, target_user: str = "") -> tuple[bool, str]:
        ta = self.visible_elements(*self.QUERY_TEXTAREA_LOCATOR)[0]
        self.safe_send_keys(ta, query_text, clear=True)

        def _loaded_users(d) -> list[str]:
            opts = [
                (o.get_attribute("value") or "", (o.get_attribute("textContent") or "").strip())
                for o in d.find_elements(By.CSS_SELECTOR, "#query_user_to option")
            ]
            return [text for val, text in opts if val.strip() and text]

        try:
            available = WebDriverWait(self.driver, 10).until(_loaded_users)
        except TimeoutException as exc:
            raise SetupError("Query To user dropdown (#query_user_to) did not load any users.") from exc

        wanted = target_user.strip().casefold()
        chosen = next(
            (name for name in available if wanted and wanted in name.casefold()),
            available[0],
        )
        self.pick_bootstrap_select("query_user_to", chosen)

        def _send():
            send_btns = self.visible_elements(*self.QUERY_SEND_BTN_LOCATOR)
            btn = send_btns[0] if send_btns else self.find_by_label("Send")
            if btn is None:
                raise LookupError("Could not locate 'Send' button (#add_query_button) for query.")
            self.click(btn)

        try:
            return self.message_after(_send, timeout=15)
        except TimeoutException:
            current_val = (
                self.visible_elements(*self.QUERY_TEXTAREA_LOCATOR)[0].get_attribute("value") or ""
            ).strip()
            if not current_val:
                return True, f"Query sent to '{chosen}' successfully."
            raise

    def send_query(self, query_text: str, target_user: str = "") -> tuple[bool, str]:
        if self.has_query_composer():
            return self._send_inline_query(query_text, target_user=target_user)

        root = self.open_query_panel()
        add_btn = self.find_by_label("Add", root=root)
        if add_btn is not None:
            self.click(add_btn)
            self.wait_for_ajax_idle()

        modal = (self.visible_elements(*self.QUERY_MODAL_LOCATOR) or [root])[0]
        query_field = (
            self.find_field("Query", root=modal)
            or self.find_field("Message", root=modal)
            or self.find_field("Description", root=modal)
        )
        if query_field is None:
            raise SetupError("Could not locate query text input.")
        self.safe_send_keys(query_field, query_text, clear=True)

        user_selected = False
        for label in ("User", "Select User", "To", "Send To"):
            if self.find_field(label, root=modal) is not None:
                self.select_option(label, target_user, root=modal)
                user_selected = True
                break
        if not user_selected:
            raise SetupError(f"Could not locate user selector to assign query to '{target_user}'.")

        def _save():
            btn = self.find_by_label("Save", root=modal) or self.find_by_label("Submit", root=modal)
            if btn is None:
                raise LookupError("Could not locate 'Save' button for query.")
            self.click(btn)

        return self.message_after(_save)

    def has_answer_form(self) -> bool:
        return bool(self.visible_elements(*self.ANSWER_TEXTAREA_LOCATOR))

    def _answer_inline_query(self, answer_text: str) -> tuple[bool, str]:
        ta = self.visible_elements(*self.ANSWER_TEXTAREA_LOCATOR)[0]
        self.safe_send_keys(ta, answer_text, clear=True)
        btn = WebDriverWait(self.driver, 8).until(
            EC.element_to_be_clickable(self.ANSWER_SUBMIT_BTN_LOCATOR)
        )

        def _submit():
            self.click(btn)

        try:
            return self.message_after(_submit, timeout=15)
        except TimeoutException:
            if not self.has_answer_form():
                return True, "Query answer submitted successfully."
            remaining = (
                self.visible_elements(*self.ANSWER_TEXTAREA_LOCATOR)[0].get_attribute("value") or ""
            ).strip()
            if not remaining:
                return True, "Query answer submitted successfully."
            raise

    def answer_query(self, answer_text: str) -> tuple[bool, str]:
        if self.has_answer_form():
            return self._answer_inline_query(answer_text)

        add_btn = self.find_by_label("Add")
        if add_btn is not None:
            self.click(add_btn)
            self.wait_for_ajax_idle()

        modal = (self.visible_elements(*self.QUERY_MODAL_LOCATOR) or [None])[0]
        answer_field = (
            self.find_field("Answer", root=modal)
            or self.find_field("Reply", root=modal)
            or self.find_field("Query", root=modal)
            or self.find_field("Comment", root=modal)
        )
        if answer_field is None:
            raise SetupError("Could not locate query answer input field.")
        self.safe_send_keys(answer_field, answer_text, clear=True)

        def _submit():
            btn = self.find_by_label("Submit", root=modal) or self.find_by_label("Save", root=modal)
            if btn is None:
                raise LookupError("Could not locate 'Submit' button for query answer.")
            self.click(btn)

        return self.message_after(_submit)
