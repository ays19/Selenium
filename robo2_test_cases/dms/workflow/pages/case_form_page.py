"""Page Object for initiating new Workflow cases and interacting with opened eForms."""
from __future__ import annotations

from datetime import datetime
import re
import time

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
                self.fast_wait(10).until(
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

            cells = [td for td in matched_row.find_elements(By.TAG_NAME, "td") if td.is_displayed()]
            self.double_click(cells[0] if cells else matched_row)
            try:
                WebDriverWait(self.driver, 6, poll_frequency=0.25).until(
                    lambda _d: bool(
                        self.visible_elements(*self.EFORM_LOCATOR)
                        or self.visible_elements(*self.SUBMIT_BTN_LOCATOR)
                    )
                )
            except TimeoutException:
                # Fallback: trigger jQuery DataTables dblclick directly if native ActionChains missed
                self.driver.execute_script(
                    "if (window.jQuery) { window.jQuery(arguments[0]).trigger('dblclick'); }",
                    matched_row,
                )
                WebDriverWait(self.driver, 12, poll_frequency=0.25).until(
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
    def _is_calendar_year(value: str) -> bool:
        return value.isdigit() and len(value) == 4 and 1900 <= int(value) <= 2100

    @classmethod
    def parse_app_id_from_text(cls, text: str) -> str:
        """Extract an application ID (e.g. APP-1234, #12345, or 5+ digit ID) from text, ignoring calendar years."""
        if not text:
            return ""
        for pattern in (
            r"\bAPP[-_]?\d+\b",
            r"(?:app(?:lication)?\s*(?:id|no\.?|number)?\s*[:#-]?\s*)(\d{3,})",
            r"#(\d{3,})",
            r"\b(\d{5,})\b",
            r"\b(\d{4})\b",
        ):
            for match in re.finditer(pattern, text, re.I):
                candidate = (match.group(1) if match.lastindex else match.group(0)).strip()
                if candidate and not cls._is_calendar_year(candidate):
                    return candidate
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
                attr = (el.get_attribute("data-app-id") or "").strip()
                if attr and not self._is_calendar_year(attr):
                    return attr
                parsed = self.parse_app_id_from_text(el.text or "")
                if parsed:
                    return parsed
            except StaleElementReferenceException:
                continue

        url_match = re.search(r"/(\d{4,})(?:/|$|\?)", self.driver.current_url)
        if url_match and not self._is_calendar_year(url_match.group(1)):
            return url_match.group(1)
        return ""

    def assert_application_opened(self, expected_app_id: str = "", timeout: int = 12) -> str:
        """Wait for the eForm or Submit/Approve bar to appear and assert the expected application opened."""
        try:
            WebDriverWait(self.driver, timeout, poll_frequency=0.2).until(
                lambda _d: bool(
                    self.visible_elements(*self.EFORM_LOCATOR)
                    or self.visible_elements(*self.SUBMIT_BTN_LOCATOR)
                )
            )
        except TimeoutException as exc:
            raise AssertionError(
                f"Application form (#new_form) did not open within {timeout}s"
                f"{f' for App ID {expected_app_id!r}' if expected_app_id else ''}."
            ) from exc

        self.assert_accessible()
        opened_app_id = self.extract_app_id()
        if expected_app_id:
            wanted = expected_app_id.strip().casefold()
            in_extracted = opened_app_id.strip().casefold() == wanted
            in_body = wanted in self.body_text().casefold()
            if not (in_extracted or in_body):
                raise AssertionError(
                    f"Opened application does not match expected App ID '{expected_app_id}' "
                    f"(extracted: '{opened_app_id}')."
                )
        return opened_app_id or expected_app_id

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

    def fill_required_fields_defaults(
        self,
        tag: str = "",
        skip_first_text: bool = False,
    ) -> list[str]:
        """Populate visible enabled eForm inputs, selects (native/bootstrap-select/Select2), radios, and required checkboxes."""
        filled: list[str] = []
        sample_text = f"Auto {tag}".strip() if tag else "Automated Test"
        new_forms = self.visible_elements(*self.EFORM_LOCATOR)
        containers = new_forms or self.visible_elements(*self.EFORM_CONTAINER_LOCATOR)
        scope = containers[0] if new_forms else (containers[-1] if containers else None)

        # Single-RPC DOM scan identifies empty, actionable fields across text, number, email, date, select, radio, checkbox
        candidates = self.driver.execute_script(
            """
            var root = arguments[0] || document;
            var nodes = root.querySelectorAll("input:not([type='hidden']), textarea, select");
            var skipTypes = {submit:1, button:1, reset:1, file:1, search:1};
            var out = [];
            var radioGroups = {};
            for (var i = 0; i < nodes.length; i++) {
                var el = nodes[i];
                if (el.readOnly || el.disabled) continue;
                var id = (el.id || '').trim();
                var name = (el.name || '').trim();
                if (id === 'search_text' || name.indexOf('init_') === 0 || name === '_tasks_label_') continue;
                if (el.closest('.bs-searchbox, .select2-search')) continue;
                var tag = el.tagName.toLowerCase();
                var st = window.getComputedStyle(el);
                var visible = st && st.display !== 'none' && st.visibility !== 'hidden'
                    && (el.offsetWidth > 0 || el.offsetHeight > 0);
                if (tag === 'select') {
                    var curVal = (el.value || '').trim();
                    if (curVal) continue;
                    var firstOpt = '';
                    var firstVal = '';
                    for (var j = 0; j < el.options.length; j++) {
                        if ((el.options[j].value || '').trim()) {
                            firstOpt = (el.options[j].textContent || '').trim();
                            firstVal = (el.options[j].value || '').trim();
                            break;
                        }
                    }
                    if (!firstOpt) continue;
                    var isSelect2 = el.classList.contains('select2-hidden-accessible')
                        || Boolean(el.parentElement && el.parentElement.querySelector('.select2-container'));
                    out.push({
                        el: el, tag: 'select', id: id, name: name, visible: visible,
                        firstOpt: firstOpt, firstVal: firstVal, isSelect2: isSelect2
                    });
                } else {
                    var itype = (el.getAttribute('type') || 'text').toLowerCase();
                    if (skipTypes[itype]) continue;
                    if (itype === 'radio') {
                        var rReq = el.required || el.getAttribute('aria-required') === 'true'
                            || (el.className || '').indexOf('required') !== -1;
                        if (!rReq) continue;
                        var gkey = name || id || ('radio_' + i);
                        if (!radioGroups[gkey]) radioGroups[gkey] = {checked: false, first: null, name: gkey};
                        if (el.checked) radioGroups[gkey].checked = true;
                        else if (!radioGroups[gkey].first) radioGroups[gkey].first = el;
                        continue;
                    }
                    if (itype === 'checkbox') {
                        if (el.checked) continue;
                        var isReq = el.required || el.getAttribute('aria-required') === 'true'
                            || (el.className || '').indexOf('required') !== -1;
                        if (isReq) {
                            out.push({el: el, tag: 'input', id: id, name: name, itype: 'checkbox', visible: visible});
                        }
                        continue;
                    }
                    if (!visible) continue;
                    if ((el.value || '').trim()) continue;
                    out.push({el: el, tag: tag, id: id, name: name, itype: itype, visible: true});
                }
            }
            Object.keys(radioGroups).forEach(function(k) {
                var grp = radioGroups[k];
                if (!grp.checked && grp.first) {
                    out.push({el: grp.first, tag: 'input', id: grp.first.id || '', name: grp.name, itype: 'radio', visible: true});
                }
            });
            return out;
            """,
            scope,
        ) or []

        skipped_text = False
        for item in candidates:
            try:
                elem = item["el"]
                elem_id = item.get("id", "")
                elem_name = item.get("name", "")
                if item.get("tag") == "select":
                    first_opt = item.get("firstOpt", "")
                    first_val = item.get("firstVal", "")
                    if item.get("visible"):
                        Select(elem).select_by_visible_text(first_opt)
                        filled.append(elem_name or elem_id or "select")
                    elif elem_id and self.visible_elements(By.CSS_SELECTOR, f"button[data-id='{elem_id}']"):
                        self.pick_bootstrap_select(elem_id, first_opt)
                        filled.append(elem_name or elem_id)
                    elif item.get("isSelect2") and first_val:
                        self.driver.execute_script(
                            "var el = arguments[0], v = arguments[1];"
                            "el.value = v;"
                            "if (window.jQuery) { window.jQuery(el).val(v).trigger('change'); }"
                            "else { el.dispatchEvent(new Event('change', {bubbles: true})); }",
                            elem,
                            first_val,
                        )
                        filled.append(elem_name or elem_id or "select2")
                    continue

                itype = item.get("itype", "text")
                if itype in ("radio", "checkbox"):
                    # Material/Bootstrap themes often hide native <input type=radio/checkbox> with opacity:0
                    # behind a <label>/<i class='input-helper'>, so toggle via JS instead of Selenium click().
                    self.driver.execute_script(
                        """
                        var el = arguments[0];
                        var lbl = el.closest('label') || (el.id ? document.querySelector("label[for='" + el.id + "']") : null);
                        if (lbl && lbl.getClientRects().length) {
                            lbl.click();
                        }
                        if (!el.checked) {
                            el.checked = true;
                            el.dispatchEvent(new Event('input', {bubbles: true}));
                            el.dispatchEvent(new Event('change', {bubbles: true}));
                            if (window.jQuery) { window.jQuery(el).trigger('change'); }
                        }
                        """,
                        elem,
                    )
                    filled.append(elem_name or elem_id or itype)
                    continue

                if skip_first_text and not skipped_text and itype in ("text", "textarea"):
                    skipped_text = True
                    continue

                descriptor = f"{elem_id} {elem_name}".lower()
                now_dt = datetime.now()
                if itype == "email" or "email" in descriptor:
                    val = "auto.qa@example.com"
                elif itype == "date":
                    val = now_dt.strftime("%Y-%m-%d")
                elif itype == "datetime-local":
                    val = now_dt.strftime("%Y-%m-%dT%H:%M")
                elif itype == "url":
                    val = "https://example.com"
                elif itype == "tel" or any(w in descriptor for w in ("phone", "mobile")):
                    val = "01700000000"
                elif itype == "number" or any(
                    w in descriptor for w in ("age", "amount", "price", "qty", "quantity", "count")
                ):
                    val = "25"
                else:
                    val = sample_text
                self.safe_send_keys(elem, val, clear=True)
                filled.append(elem_name or elem_id or itype)
            except StaleElementReferenceException:
                continue
        return filled

    def clear_first_text_field(self) -> str:
        """Clear the first visible editable text field inside `#new_form` and return its key."""
        scope = (self.visible_elements(*self.EFORM_LOCATOR) or [self.driver])[0]
        for elem in scope.find_elements(By.CSS_SELECTOR, "input[type='text'], textarea"):
            if elem.is_displayed() and elem.is_enabled() and not elem.get_attribute("readonly"):
                key = (elem.get_attribute("name") or elem.get_attribute("id") or elem.get_attribute("placeholder") or "").strip()
                self.safe_send_keys(elem, "", clear=True)
                return key
        return ""

    def update_first_text_field(self, new_value: str) -> str:
        """Overwrite the first visible, editable text field of the eForm and return its name/id."""
        scope = (self.visible_elements(*self.EFORM_LOCATOR) or [self.driver])[0]
        for elem in scope.find_elements(By.CSS_SELECTOR, "input[type='text'], textarea"):
            if elem.is_displayed() and elem.is_enabled() and not elem.get_attribute("readonly"):
                key = (elem.get_attribute("name") or elem.get_attribute("id") or elem.get_attribute("placeholder") or "").strip()
                self.safe_send_keys(elem, new_value, clear=True)
                return key
        raise SetupError("No editable text field was found on the eForm.")

    def read_eform_field_values(self) -> dict[str, str]:
        """Read all eForm field values strictly inside `#new_form` (including selects, radios, checkboxes)."""
        new_forms = self.visible_elements(*self.EFORM_LOCATOR)
        containers = new_forms or self.visible_elements(*self.EFORM_CONTAINER_LOCATOR)
        scope = containers[0] if new_forms else (containers[-1] if containers else None)
        raw = self.driver.execute_script(
            """
            var root = arguments[0] || document;
            var out = {};
            var nodes = root.querySelectorAll("input:not([type='hidden']), textarea, select");
            for (var i = 0; i < nodes.length; i++) {
                var el = nodes[i];
                var id = (el.getAttribute('id') || '').trim();
                var name = (el.getAttribute('name') || '').trim();
                if (id === 'search_text' || name.indexOf('init_') === 0 || name === '_tasks_label_') continue;
                if (el.closest('.bs-searchbox, .select2-search')) continue;
                var key = (name || id || el.getAttribute('placeholder') || '').trim();
                if (!key) continue;
                var tag = el.tagName.toLowerCase();
                var st = window.getComputedStyle(el);
                var visible = el.getClientRects().length > 0 && st && st.display !== 'none' && st.visibility !== 'hidden';
                if (tag === 'select') {
                    var backed = visible || Boolean(id && document.querySelector("button[data-id='" + id + "']"))
                        || el.classList.contains('select2-hidden-accessible');
                    if (!backed) continue;
                    var opt = el.options[el.selectedIndex];
                    out[key] = (opt && (opt.value || '').trim()) ? (opt.textContent || '').trim() : '';
                } else {
                    if (!visible) continue;
                    var itype = (el.getAttribute('type') || 'text').toLowerCase();
                    if (itype === 'submit' || itype === 'button' || itype === 'reset' || itype === 'file') continue;
                    if (itype === 'radio') {
                        if (el.checked) out[key] = (el.value || 'checked').trim();
                    } else if (itype === 'checkbox') {
                        out[key] = el.checked ? (el.value || 'checked').trim() : '';
                    } else {
                        out[key] = (el.value || '').trim();
                    }
                }
            }
            return out;
            """,
            scope,
        )
        return dict(raw or {})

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
            primary = self.visible_elements(*self.SAVE_CONTINUE_BTN_LOCATOR)
            btn = primary[0] if primary else (self.find_by_label("Save") or self.find_by_label("Update"))
            if btn is None:
                raise LookupError("Could not locate 'Save' (#save_and_cont) button on the eForm.")
            self.click(btn)
            self.confirm_any(("yes", "ok", "save", "confirm"), swal_only=True)

        return self.message_after(_act)

    def has_saved_status(self, save_message: str = "") -> bool:
        """Verify genuine saved confirmation (toast/status badge) — never match the global 'Draft' sidebar link."""
        if save_message and "saved" in save_message.casefold():
            return True
        popup = self.popup_text().casefold()
        if "saved" in popup:
            return True
        status_els = self.visible_elements(
            By.CSS_SELECTOR,
            ".alert-success, .toast-success, [data-growl='container'], .badge, .label, .status-badge, #save_status",
        )
        for el in status_els:
            if "saved" in (el.text or "").casefold():
                return True
        return False

    def _has_action_button(
        self,
        primary_locator: tuple[str, str],
        fallback_labels: tuple[str, ...],
        require_eform: bool = False,
    ) -> bool:
        if self.visible_elements(*primary_locator):
            return True
        if require_eform and not self.visible_elements(*self.EFORM_LOCATOR):
            return False
        wanted = tuple(lbl.casefold() for lbl in fallback_labels)
        for btn in self.visible_elements(By.CSS_SELECTOR, "button, a.btn, input[type='submit'], input[type='button']"):
            text = (btn.text or btn.get_attribute("value") or "").strip().casefold()
            if text and any(w in text for w in wanted):
                return True
        return False

    def has_recheck_button(self) -> bool:
        return self._has_action_button(self.RECHECK_BTN_LOCATOR, ("recheck",))

    def has_reject_button(self) -> bool:
        return self._has_action_button(self.REJECT_BTN_LOCATOR, ("reject",))

    def has_approve_button(self) -> bool:
        return self._has_action_button(
            self.SUBMIT_BTN_LOCATOR,
            ("approve", "submit/approve", "submit", "complete"),
            require_eform=True,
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
        self._install_notify_hook()
        self.click(btn)

        wanted_confirms = tuple(lbl.strip().lower() for lbl in confirm_labels if lbl and lbl.strip())
        last_confirm_ts = 0.0
        confirm_attempts = 0

        def _poll_submit(d):
            nonlocal last_confirm_ts, confirm_attempts
            now_t = time.monotonic()
            for modal in d.find_elements(By.CSS_SELECTOR, ".swal2-modal, .swal2-popup, .modal.in, .modal.show"):
                try:
                    if not modal.is_displayed():
                        continue
                    cls = (modal.get_attribute("class") or "").lower()
                    is_swal = "swal2-modal" in cls or "swal2-popup" in cls
                    if is_swal and not self._is_swal_prompt(modal):
                        continue
                    modal_txt = (modal.text or "").casefold()
                    if is_swal and "upload files" in modal_txt and "dms" in modal_txt:
                        cancel_btns = [
                            b for b in modal.find_elements(By.CSS_SELECTOR, ".swal2-cancel")
                            if b.is_displayed() and b.is_enabled()
                        ]
                        if cancel_btns:
                            self.click(cancel_btns[0])
                            last_confirm_ts = now_t
                            return None
                    if (now_t - last_confirm_ts) >= 0.8:
                        has_err = any(
                            e.is_displayed() for e in modal.find_elements(By.CSS_SELECTOR, ".swal2-error")
                        )
                        for cbtn in modal.find_elements(By.CSS_SELECTOR, ".swal2-confirm, button"):
                            if not (cbtn.is_displayed() and cbtn.is_enabled()):
                                continue
                            ccls = (cbtn.get_attribute("class") or "").lower()
                            if "disabled" in ccls or "swal2-cancel" in ccls:
                                continue
                            if any(w in (cbtn.text or "").lower() for w in wanted_confirms) or (
                                "swal2-confirm" in ccls and not has_err
                            ):
                                if confirm_attempts == 0:
                                    self.click(cbtn)
                                else:
                                    self.driver.execute_script("arguments[0].click();", cbtn)
                                confirm_attempts += 1
                                last_confirm_ts = now_t
                                return None
                except StaleElementReferenceException:
                    continue

            result = self._poll_visible_or_hooked_message(d, boxes_before)
            if result is not None:
                return result
            if had_new_form and not self.visible_elements(*self.EFORM_LOCATOR):
                cur_url = (d.current_url or "").lower()
                body_low = self.body_text().casefold()
                if "/login" in cur_url:
                    return False, "Session redirected to /login during submit."
                for err_w in (*self.SERVER_ERROR_WORDS, *self.GATEWAY_ERROR_WORDS, *self.ACCESS_DENIED_WORDS):
                    if err_w in body_low:
                        return False, f"Error page appeared during submit ('{err_w}')."
                return True, fallback_msg
            return None

        ok, message = WebDriverWait(self.driver, timeout, poll_frequency=0.25).until(_poll_submit)
        self._clear_notify_hook()
        self.dismiss_result_swal()
        return ok, self._clean_message_text(message)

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
            return self.fast_wait(6).until(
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
            available = self.fast_wait(10).until(_loaded_users)
        except TimeoutException as exc:
            raise SetupError("Query To user dropdown (#query_user_to) did not load any users.") from exc

        wanted = target_user.strip().casefold()
        if wanted:
            chosen = next(
                (name for name in available if wanted in name.casefold()),
                None,
            )
            if chosen is None:
                raise SetupError(
                    f"Target user '{target_user}' not found in #query_user_to. Available: {available}"
                )
        else:
            chosen = available[0]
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
            self.wait_for_ajax_idle(timeout=5)
            popup = self.popup_text()
            if popup:
                classified = self._classify_message(popup)
                if classified is not None:
                    return classified
            tas = self.visible_elements(*self.QUERY_TEXTAREA_LOCATOR)
            current_val = (tas[0].get_attribute("value") or "").strip() if tas else ""
            if not current_val:
                return True, f"Query form cleared after sending to '{chosen}' (no toast shown)."
            raise AssertionError(
                f"Query send to '{chosen}' produced no confirmation and textarea was not cleared."
            )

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
        btn = self.fast_wait(8).until(
            EC.element_to_be_clickable(self.ANSWER_SUBMIT_BTN_LOCATOR)
        )

        def _submit():
            self.click(btn)

        try:
            return self.message_after(_submit, timeout=15)
        except TimeoutException:
            self.wait_for_ajax_idle(timeout=5)
            popup = self.popup_text()
            if popup:
                classified = self._classify_message(popup)
                if classified is not None:
                    return classified
            if not self.has_answer_form():
                return True, "Query answer form closed (no toast shown)."
            remaining = (
                self.visible_elements(*self.ANSWER_TEXTAREA_LOCATOR)[0].get_attribute("value") or ""
            ).strip()
            if not remaining:
                return True, "Query answer form cleared (no toast shown)."
            raise AssertionError(
                "Query answer submission produced no confirmation and answer textarea remained populated."
            )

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