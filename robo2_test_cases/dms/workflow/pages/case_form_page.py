"""Page Object for initiating new Workflow cases and interacting with opened eForms."""
from __future__ import annotations

from pathlib import Path
import re

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select, WebDriverWait

from .base_page import BasePage, SetupError


class CaseFormPage(BasePage):
    """Encapsulates New Case initiation, eForm filling, Submit/Approve, Recheck, Reject, Draft, and Query."""

    EFORM_CONTAINER_LOCATOR = (
        By.CSS_SELECTOR,
        "#eform, #eform_container, form.eform, .eform-wrapper, form",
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

    def open_new_case_page(self, base_url: str, route: str = "/workflow/case/new_case/") -> None:
        base = base_url.rstrip("/")
        path = route if route.startswith("/") else f"/{route}"
        self.open_url(f"{base}{path}")
        self.assert_accessible()

    def start_process(self, process_name: str) -> None:
        if not process_name:
            raise SetupError("Process name must be provided to start a new case.")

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
        """Populate visible enabled required inputs that are currently empty."""
        filled: list[str] = []
        sample_text = f"Auto {tag}".strip() if tag else "Automated Test"
        containers = self.visible_elements(*self.EFORM_CONTAINER_LOCATOR)
        scope = containers[-1] if containers else None
        inputs = (
            scope.find_elements(By.CSS_SELECTOR, "input:not([type='hidden']), textarea, select")
            if scope is not None
            else self.driver.find_elements(By.CSS_SELECTOR, "input:not([type='hidden']), textarea, select")
        )

        for elem in inputs:
            try:
                if not elem.is_displayed() or not elem.is_enabled():
                    continue
                if elem.get_attribute("readonly"):
                    continue
                tag_name = elem.tag_name.lower()
                input_type = (elem.get_attribute("type") or "text").lower()
                if input_type in ("submit", "button", "reset", "file", "checkbox", "radio", "search"):
                    continue

                if tag_name == "select":
                    select = Select(elem)
                    current = select.first_selected_option.get_attribute("value") if select.options else ""
                    if not current:
                        for opt in select.options:
                            if opt.get_attribute("value"):
                                select.select_by_visible_text(opt.text)
                                filled.append(elem.get_attribute("name") or elem.get_attribute("id") or "select")
                                break
                elif not (elem.get_attribute("value") or "").strip():
                    val = "10" if input_type == "number" else sample_text
                    self.safe_send_keys(elem, val, clear=True)
                    filled.append(elem.get_attribute("name") or elem.get_attribute("id") or input_type)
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
            btn = self.find_by_label("Save as Draft") or self.find_by_label("Draft")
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

    def submit_or_approve(
        self,
        comment: str = "",
        assign_user: str | None = None,
    ) -> tuple[bool, str]:
        self._enter_optional_comment(comment)
        self._select_optional_assignee(assign_user)

        def _act():
            btn = (
                self.find_by_label("Submit")
                or self.find_by_label("Approve")
                or self.find_by_label("Submit/Approve")
            )
            if btn is None:
                raise LookupError("Could not locate 'Submit' or 'Approve' button.")
            self.click(btn)
            self.confirm_any(("yes", "ok", "submit", "approve", "confirm"))

        return self.message_after(_act)

    def recheck(self, comment: str = "") -> tuple[bool, str]:
        self._enter_optional_comment(comment)

        def _act():
            btn = (
                self.find_by_label("Recheck/Review")
                or self.find_by_label("Recheck")
                or self.find_by_label("Review")
            )
            if btn is None:
                raise LookupError("Could not locate 'Recheck/Review' button.")
            self.click(btn)
            self.confirm_any(("yes", "ok", "recheck", "review", "confirm"))

        return self.message_after(_act)

    def reject(self, comment: str = "") -> tuple[bool, str]:
        self._enter_optional_comment(comment)

        def _act():
            btn = self.find_by_label("Reject")
            if btn is None:
                raise LookupError("Could not locate 'Reject' button.")
            self.click(btn)
            self.confirm_any(("yes", "ok", "reject", "confirm"))

        return self.message_after(_act)

    # ------------------------------------------------------------------
    # Query Creation & Answer (WF-TC221 / WF-TC222)
    # ------------------------------------------------------------------

    def open_query_panel(self) -> WebElement | None:
        self.click_label("Query")
        self.wait_for_ajax_idle()
        try:
            return WebDriverWait(self.driver, 6).until(
                lambda _d: (self.visible_elements(*self.QUERY_MODAL_LOCATOR) or [None])[0]
            )
        except TimeoutException:
            return None

    def send_query(self, query_text: str, target_user: str) -> tuple[bool, str]:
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

    def answer_query(self, answer_text: str) -> tuple[bool, str]:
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
