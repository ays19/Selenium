"""Page Object for Workflow self-delegation management (/delegate_user/)."""
from __future__ import annotations

import re

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import WebDriverWait

from .base_page import BasePage, SetupError


class DelegationPage(BasePage):
    """Encapsulates adding and revoking temporary task delegations on /delegate_user/ and /workflow/manage_process/delegatee/."""

    TABLE_LOCATOR = (By.ID, "delegate_show_table")
    TABLE_ROWS_LOCATOR = (By.CSS_SELECTOR, "#delegate_show_table tbody tr")
    MANAGE_TABLE_LOCATOR = (By.ID, "manage_delegatee_table")
    MANAGE_TABLE_ROWS_LOCATOR = (By.CSS_SELECTOR, "#manage_delegatee_table tbody tr")
    ADD_BTN_SELECTORS = (
        "#add_delegate_button",
        "a[title='Add delegatee']",
        "a[title='Add Delegatee']",
    )
    ADD_MODAL_LOCATOR = (By.ID, "add_delegate_modal")
    FROM_DUTY_SELECT_LOCATOR = (By.CSS_SELECTOR, "#add_delegate_form #from_duty")
    TO_DUTY_SELECT_LOCATOR = (By.CSS_SELECTOR, "#add_delegate_form #to_duty")
    DURATION_INPUT_LOCATOR = (By.CSS_SELECTOR, "#add_delegate_form #duration_")
    SEND_PENDING_CHECKBOX_LOCATOR = (By.ID, "is_send_pending_task")
    SAVE_BTN_LOCATOR = (By.ID, "delegate_save_button_")
    DELETE_BTN_LOCATOR = (By.ID, "delete_delegate")
    EMPTY_ROW_MARKERS = ("no data", "no matching", "loading")

    def open_self_delegation(self, base_url: str, route: str = "/delegate_user/") -> None:
        base = base_url.rstrip("/")
        path = route if route.startswith("/") else f"/{route}"
        self.open_url(f"{base}{path}")
        self.assert_accessible()
        WebDriverWait(self.driver, 12).until(
            lambda _d: bool(
                self.visible_elements(*self.TABLE_LOCATOR)
                or any(self.visible_elements(By.CSS_SELECTOR, sel) for sel in self.ADD_BTN_SELECTORS)
            )
        )
        self._wait_table_loaded()

    def open_manage_delegation(
        self,
        base_url: str,
        route: str = "/workflow/manage_process/delegatee/",
    ) -> None:
        base = base_url.rstrip("/")
        path = route if route.startswith("/") else f"/{route}"
        self.open_url(f"{base}{path}")
        self.assert_accessible()
        WebDriverWait(self.driver, 12).until(
            lambda _d: bool(
                self.visible_elements(*self.MANAGE_TABLE_LOCATOR)
                or any(self.visible_elements(By.CSS_SELECTOR, sel) for sel in self.ADD_BTN_SELECTORS)
            )
        )
        self._wait_managed_table_loaded()

    def _wait_dt_loaded(
        self,
        table_css: str,
        rows_locator: tuple[str, str],
        timeout: int = 12,
    ) -> None:
        def _ready(d) -> bool:
            if self.visible_elements(By.CSS_SELECTOR, ".dataTables_processing"):
                return False
            has_dt_data = d.execute_script(
                "var sel = arguments[0];"
                "if (window.jQuery && jQuery.fn.DataTable && "
                "jQuery.fn.DataTable.isDataTable(sel)) {"
                "  return jQuery(sel).DataTable().rows().data().length > 0;"
                "}"
                "return false;",
                table_css,
            )
            if has_dt_data:
                return True
            for row in self.driver.find_elements(*rows_locator):
                low = " ".join((row.text or "").split()).casefold()
                if any(m in low for m in ("no data", "no matching", "no delegation")):
                    return True
            return False

        try:
            WebDriverWait(self.driver, timeout).until(_ready)
        except TimeoutException:
            pass

    def _wait_table_loaded(self, timeout: int = 12) -> None:
        self._wait_dt_loaded("#delegate_show_table", self.TABLE_ROWS_LOCATOR, timeout=timeout)

    def _wait_managed_table_loaded(self, timeout: int = 12) -> None:
        self._wait_dt_loaded("#manage_delegatee_table", self.MANAGE_TABLE_ROWS_LOCATOR, timeout=timeout)

    def find_active_row(self, delegatee_username: str = "") -> WebElement | None:
        target = delegatee_username.strip().casefold()
        for row in self.driver.find_elements(*self.TABLE_ROWS_LOCATOR):
            try:
                if not row.is_displayed():
                    continue
                txt = " ".join(row.text.split())
                low = txt.casefold()
                if not low or any(marker in low for marker in self.EMPTY_ROW_MARKERS):
                    continue
                if "inactive" in low or not re.search(r"\bactive\b", low):
                    continue
                if target and f"({target})" not in low and target not in low:
                    continue
                return row
            except StaleElementReferenceException:
                continue
        return None

    def add_self_delegatee(self, delegatee_username: str, timeout: int = 15) -> tuple[bool, str]:
        add_btn = None
        for sel in self.ADD_BTN_SELECTORS:
            elems = self.visible_elements(By.CSS_SELECTOR, sel)
            if elems:
                add_btn = elems[0]
                break
        if add_btn is None:
            raise LookupError("Could not locate 'Add delegatee' button on /delegate_user/.")

        self.click(add_btn)
        target_tag = f"({delegatee_username.strip().casefold()})"

        def _option_value(d) -> str | None:
            if not self.visible_elements(*self.ADD_MODAL_LOCATOR):
                return None
            return d.execute_script(
                """
                var target = arguments[0];
                var opts = document.querySelectorAll('#add_delegate_form #to_duty option');
                for (var i = 0; i < opts.length; i++) {
                    var val = (opts[i].value || '').trim();
                    var txt = (opts[i].textContent || '').trim().toLowerCase();
                    if (val && txt.indexOf(target) !== -1) {
                        return val;
                    }
                }
                return null;
                """,
                target_tag,
            )

        option_val = WebDriverWait(self.driver, timeout).until(_option_value)
        selected_val = self.driver.execute_script(
            """
            var val = arguments[0];
            var $sel = $('#add_delegate_form #to_duty');
            $sel.selectpicker('val', val).trigger('change');
            return $sel.val();
            """,
            option_val,
        )
        if str(selected_val or "").strip() != str(option_val).strip():
            raise AssertionError(
                f"Failed to select delegatee '{delegatee_username}' (expected value '{option_val}', got '{selected_val}')."
            )

        WebDriverWait(self.driver, 5).until(
            lambda _d: any(
                (el.get_attribute("value") or "").strip()
                for el in self.driver.find_elements(*self.DURATION_INPUT_LOCATOR)
            )
        )

        def _act() -> None:
            btns = self.visible_elements(*self.SAVE_BTN_LOCATOR)
            if not btns:
                raise LookupError("Could not locate 'Save' button inside Add Delegatee modal.")
            self.click(btns[0])

        ok, message = self.message_after(_act, timeout=timeout)
        try:
            WebDriverWait(self.driver, 6).until(
                lambda _d: not self.visible_elements(*self.ADD_MODAL_LOCATOR)
            )
        except TimeoutException:
            pass
        self._wait_table_loaded()
        return ok, message

    def _revoke_active_via_api(self, delegatee_username: str = "") -> tuple[bool, str]:
        result = self.driver.execute_async_script(
            """
            var wanted = (arguments[0] || '').trim().toLowerCase();
            var cb = arguments[arguments.length - 1];
            try {
                var dt = window.jQuery && jQuery.fn.DataTable
                    ? jQuery('#delegate_show_table').DataTable()
                    : null;
                var rows = dt ? dt.rows().data().toArray() : [];
                var active = rows.filter(function(r) { return r && r.is_active === 1; });
                var target = null;
                if (wanted) {
                    target = active.find(function(r) {
                        return (r.username || '').trim().toLowerCase() === wanted;
                    }) || active[0];
                } else {
                    target = active[0];
                }
                if (!target) {
                    cb({ok: true, reloaded: false, detail: 'No active delegation to revoke.'});
                    return;
                }
                var base = (typeof delegate_url !== 'undefined' && delegate_url)
                    ? delegate_url
                    : '/api/v1/delegate/';
                jQuery.ajax({
                    type: 'DELETE',
                    url: base + target.id + '/',
                    dataType: 'json',
                    success: function(data) {
                        if (typeof reloadDataTable === 'function') {
                            reloadDataTable();
                        }
                        cb({ok: true, reloaded: true, detail: (data && data.detail) || 'Revoked'});
                    },
                    error: function(xhr, _status, err) {
                        cb({ok: false, reloaded: false, detail: 'HTTP ' + xhr.status + ': ' + (xhr.responseText || err)});
                    }
                });
            } catch (exc) {
                cb({ok: false, reloaded: false, detail: String(exc)});
            }
            """,
            delegatee_username,
        )
        ok = bool(result and result.get("ok"))
        detail = str((result or {}).get("detail") or "Unknown API revoke response.")
        if ok and result.get("reloaded"):
            self._wait_table_loaded()
        return ok, detail

    def revoke_active_self_delegation(
        self, delegatee_username: str = "", timeout: int = 15
    ) -> tuple[bool, str]:
        self._wait_table_loaded()
        initial_row = self.find_active_row(delegatee_username)
        if initial_row is None and delegatee_username:
            initial_row = self.find_active_row("")
        if initial_row is None:
            return True, "No active delegation to revoke."

        def _act() -> None:
            active_row = WebDriverWait(self.driver, 5).until(
                lambda _d: self.find_active_row(delegatee_username)
                or (self.find_active_row("") if delegatee_username else None)
            )
            if active_row is None:
                raise AssertionError("Active delegation row disappeared before revoke.")
            self.click(active_row)
            refreshed_row = WebDriverWait(self.driver, 5).until(
                lambda _d: self.find_active_row(delegatee_username)
                or (self.find_active_row("") if delegatee_username else None)
            )
            if refreshed_row is None:
                raise AssertionError("Active delegation row disappeared after selection.")

            has_selected_data = self.driver.execute_script(
                """
                var row = arguments[0];
                if (window.jQuery && jQuery.fn.DataTable) {
                    var dt = jQuery('#delegate_show_table').DataTable();
                    if (!dt.row('.selected').data()) {
                        dt.$('tr.selected').removeClass('selected');
                        row.classList.add('selected');
                        if (typeof DTShowHidePopUp === 'function') { DTShowHidePopUp(true); }
                    }
                    if (!dt.row('.selected').data()) {
                        return false;
                    }
                    jQuery('#delete_delegate').trigger('click');
                    return true;
                }
                row.classList.add('selected');
                var btn = document.getElementById('delete_delegate');
                if (btn) btn.click();
                return Boolean(btn);
                """,
                refreshed_row,
            )
            if not has_selected_data:
                raise AssertionError("DataTables selected row data is missing before revoke.")
            confirmed = self.confirm("revoke", timeout=8) or self.confirm("yes", timeout=4)
            if not confirmed:
                raise AssertionError("Revoke confirmation dialog did not appear.")

        try:
            ok, message = self.message_after(_act, timeout=min(timeout, 8))
            if ok:
                self._wait_table_loaded()
                if self.find_active_row(delegatee_username) is None:
                    return ok, message
        except (TimeoutException, AssertionError):
            pass

        return self._revoke_active_via_api(delegatee_username)

    # ------------------------------------------------------------------
    # Admin Manage Delegation (/workflow/manage_process/delegatee/)
    # ------------------------------------------------------------------

    @staticmethod
    def _matches_user_text(text: str, username: str) -> bool:
        target = username.strip().casefold()
        if not target:
            return True
        low = text.casefold()
        return f"({target})" in low or target in low

    def find_active_managed_row(
        self,
        delegator_username: str = "",
        delegatee_username: str = "",
    ) -> WebElement | None:
        for row in self.driver.find_elements(*self.MANAGE_TABLE_ROWS_LOCATOR):
            try:
                if not row.is_displayed():
                    continue
                txt = " ".join(row.text.split())
                low = txt.casefold()
                if not low or any(marker in low for marker in self.EMPTY_ROW_MARKERS):
                    continue
                if any(w in low for w in ("inactive", "revoked", "expired")) or not re.search(r"\bactive\b", low):
                    continue
                cells = [c.text.strip() for c in row.find_elements(By.TAG_NAME, "td")]
                delegator_text = cells[0] if len(cells) > 0 else txt
                delegatee_text = cells[1] if len(cells) > 1 else txt
                if not self._matches_user_text(delegator_text, delegator_username):
                    continue
                if not self._matches_user_text(delegatee_text, delegatee_username):
                    continue
                return row
            except StaleElementReferenceException:
                continue
        return None

    def add_managed_delegation(
        self,
        delegator_username: str,
        delegatee_username: str,
        send_pending_task: bool = False,
        timeout: int = 15,
    ) -> tuple[bool, str]:
        add_btn = None
        for sel in self.ADD_BTN_SELECTORS:
            elems = self.visible_elements(By.CSS_SELECTOR, sel)
            if elems:
                add_btn = elems[0]
                break
        if add_btn is None:
            raise LookupError("Could not locate 'Add Delegatee' button on /workflow/manage_process/delegatee/.")

        self.click(add_btn)
        from_tag = f"({delegator_username.strip().casefold()})"
        to_tag = f"({delegatee_username.strip().casefold()})"

        def _both_option_values(d) -> tuple[str, str] | None:
            if not self.visible_elements(*self.ADD_MODAL_LOCATOR):
                return None
            pair = d.execute_script(
                """
                var fromTag = arguments[0];
                var toTag = arguments[1];
                function findVal(selCss, tag) {
                    var opts = document.querySelectorAll(selCss);
                    for (var i = 0; i < opts.length; i++) {
                        var val = (opts[i].value || '').trim();
                        var txt = (opts[i].textContent || '').trim().toLowerCase();
                        if (val && txt.indexOf(tag) !== -1) {
                            return val;
                        }
                    }
                    return null;
                }
                var f = findVal('#add_delegate_form #from_duty option', fromTag);
                var t = findVal('#add_delegate_form #to_duty option', toTag);
                return (f && t) ? [f, t] : null;
                """,
                from_tag,
                to_tag,
            )
            return (str(pair[0]), str(pair[1])) if pair else None

        try:
            from_val, to_val = WebDriverWait(self.driver, timeout).until(_both_option_values)
        except TimeoutException as exc:
            raise SetupError(
                f"Could not find delegator '{delegator_username}' and delegatee '{delegatee_username}' "
                "in #add_delegate_form dropdowns."
            ) from exc
        selected = self.driver.execute_script(
            """
            var fromVal = arguments[0];
            var toVal = arguments[1];
            var sendPending = Boolean(arguments[2]);
            var $from = $('#add_delegate_form #from_duty');
            var $to = $('#add_delegate_form #to_duty');
            $from.selectpicker('val', fromVal).trigger('change');
            $to.selectpicker('val', toVal).trigger('change');
            $('#is_send_pending_task').prop('checked', sendPending).trigger('change');
            return [String($from.val() || ''), String($to.val() || '')];
            """,
            from_val,
            to_val,
            bool(send_pending_task),
        )
        if selected != [from_val, to_val]:
            raise AssertionError(
                f"Failed to select managed delegation {delegator_username} -> {delegatee_username}: "
                f"expected {[from_val, to_val]}, got {selected}."
            )

        WebDriverWait(self.driver, 5).until(
            lambda _d: any(
                (el.get_attribute("value") or "").strip()
                for el in self.driver.find_elements(*self.DURATION_INPUT_LOCATOR)
            )
        )

        def _act() -> None:
            btns = self.visible_elements(*self.SAVE_BTN_LOCATOR)
            if not btns:
                raise LookupError("Could not locate 'Save' button inside Add Delegatee modal.")
            self.click(btns[0])

        ok, message = self.message_after(_act, timeout=timeout)
        try:
            WebDriverWait(self.driver, 6).until(
                lambda _d: not self.visible_elements(*self.ADD_MODAL_LOCATOR)
            )
        except TimeoutException:
            pass
        self._wait_managed_table_loaded()
        return ok, message

    def revoke_active_managed_delegation(
        self,
        delegator_username: str,
        delegatee_username: str = "",
        timeout: int = 15,
    ) -> tuple[bool, str]:
        self._wait_managed_table_loaded(timeout=timeout)
        result = self.driver.execute_async_script(
            """
            var delegator = (arguments[0] || '').trim().toLowerCase();
            var delegatee = (arguments[1] || '').trim().toLowerCase();
            var cb = arguments[arguments.length - 1];
            try {
                var dt = window.jQuery && jQuery.fn.DataTable
                    ? jQuery('#manage_delegatee_table').DataTable()
                    : null;
                var rows = dt ? dt.rows().data().toArray() : [];
                var active = rows.filter(function(r) { return r && r.is_active === 1; });
                var matches = function(fieldVal, wanted) {
                    if (!wanted) return true;
                    var low = String(fieldVal || '').toLowerCase();
                    return low.indexOf('(' + wanted + ')') !== -1 || low.indexOf(wanted) !== -1;
                };
                var target = active.find(function(r) {
                    return matches(r.delegator_name, delegator) && matches(r.delegatee_name, delegatee);
                });
                if (!target) {
                    cb({ok: true, reloaded: false, detail: 'No active managed delegation to revoke.'});
                    return;
                }
                var base = (typeof manage_delegatee_url !== 'undefined' && manage_delegatee_url)
                    ? manage_delegatee_url
                    : '/api/v1/workflow/manage-delegatee/';
                jQuery.ajax({
                    type: 'DELETE',
                    url: base + target.id + '/',
                    success: function() {
                        if (typeof reloadTable === 'function') {
                            reloadTable();
                        }
                        cb({ok: true, reloaded: true, detail: 'Managed delegation revoked.'});
                    },
                    error: function(xhr, _status, err) {
                        cb({ok: false, reloaded: false, detail: 'HTTP ' + xhr.status + ': ' + (xhr.responseText || err)});
                    }
                });
            } catch (exc) {
                cb({ok: false, reloaded: false, detail: String(exc)});
            }
            """,
            delegator_username,
            delegatee_username,
        )
        ok = bool(result and result.get("ok"))
        detail = str((result or {}).get("detail") or "Unknown API revoke response.")
        if ok and result.get("reloaded"):
            self._wait_managed_table_loaded()
        return ok, detail
