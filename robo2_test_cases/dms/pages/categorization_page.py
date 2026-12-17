"""Page Object for Categorization, Deleted Categories, Doc-Type Settings & Metadata."""
from __future__ import annotations

from datetime import datetime
import re

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

import dms_config as cfg

from .base_page import BasePage, SetupError


class CategorizationPage(BasePage):
    """Encapsulates Categorization, Deleted Root, Doc-Type Settings & Metadata rules."""

    ADD_BTN = (By.ID, "add_btn")
    MORE_BTN = (By.ID, "more_btn")
    UPDATE_BTN = (By.ID, "update_btn")
    DELETE_BTN = (By.ID, "delete_btn")
    ADD_META_MODAL = "#add_new_metafield"
    UNIQUENESS_BUILDER = "doc_uniqueness_condition_builder"

    def __init__(self, driver, wait):
        super().__init__(driver, wait)
        self._created_test_items: list[tuple[str, str | None]] = []
        self._item_parents: dict[str, str | None] = {}

    _PICK_UNIQUE_FIELD_JS = """
    var names = arguments[0], used = arguments[1], root = document.getElementById(arguments[2]);
    var selects = root ? root.querySelectorAll('select') : [];
    function matches(opt, list) {
        var text = opt.text.trim().toLowerCase();
        var val = (opt.value || '').trim().toLowerCase();
        for (var k = 0; k < list.length; k++) {
            if (list[k] && (val === list[k] || text === list[k] || text.indexOf(list[k]) !== -1)) return true;
        }
        return false;
    }
    function fire(s) {
        if (window.$) {
            $(s).trigger('change');
            if ($.fn.selectpicker) $(s).selectpicker('refresh');
        } else {
            s.dispatchEvent(new Event('change', {bubbles: true}));
        }
    }
    for (var i = 0; i < selects.length; i++) {
        var s = selects[i];
        var current = s.options[s.selectedIndex];
        if (used.length && current && matches(current, used)) continue;
        for (var j = 0; j < s.options.length; j++) {
            if (matches(s.options[j], names)) {
                s.value = s.options[j].value;
                fire(s);
                return true;
            }
        }
    }
    return false;
    """

    _SET_UNIQUE_OP_JS = """
    var want = arguments[0], root = document.getElementById(arguments[1]);
    var selects = root ? root.querySelectorAll('select') : [];
    for (var i = 0; i < selects.length; i++) {
        var s = selects[i];
        for (var j = 0; j < s.options.length; j++) {
            if (s.options[j].text.trim().toLowerCase() === want) {
                s.value = s.options[j].value;
                if (window.$) {
                    $(s).trigger('change');
                    if ($.fn.selectpicker) $(s).selectpicker('refresh');
                } else {
                    s.dispatchEvent(new Event('change', {bubbles: true}));
                }
                return true;
            }
        }
    }
    return false;
    """

    
    # Tree Selection & More Menu Helpers
    

    def open_root(self) -> None:
        self.driver.get(cfg.ROOT_URL)
        self.wait_for_page_load()
        self.wait_for_ajax_idle(timeout=6)

    def _find_doc_list_row(self, name: str):
        q = self.xpath_text(name)
        xp = (
            f"//table[@id='all_doc_list']//tr[contains(@class,'clickie')]"
            f"[td[1][normalize-space(.)={q} or starts-with(normalize-space(.), concat({q}, ' ('))]]"
        )
        return WebDriverWait(self.driver, 10).until(
            lambda d: next(iter(d.find_elements(By.XPATH, xp)), None)
        )

    def _enter_folder(self, parent: str) -> None:
        row = self._find_doc_list_row(parent)
        cells = row.find_elements(By.TAG_NAME, "td")
        target = cells[0] if cells else row
        self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", target)
        ActionChains(self.driver).double_click(target).perform()
        try:
            WebDriverWait(self.driver, 8).until(lambda _d: bool(self.visible("#back_button")))
        except TimeoutException:
            pass
        self.wait_for_ajax_idle(timeout=5)

    def open_folder(self, parent: str | None = None, force_reload: bool = False) -> None:
        on_root = (self.driver.current_url or "").split("?")[0].rstrip("/") == cfg.ROOT_URL.rstrip("/")
        in_subfolder = bool(self.visible("#back_button"))
        modal_open = bool(self.visible(".modal.in, .modal.show"))
        if force_reload or modal_open or not on_root or (parent is None and in_subfolder) or (parent is not None):
            self.open_root()
            try:
                WebDriverWait(self.driver, 10, poll_frequency=0.15).until(
                    lambda d: d.find_elements(By.CSS_SELECTOR, "#all_doc_list tbody tr.clickie")
                )
            except TimeoutException:
                pass
            if parent:
                self._enter_folder(parent)
        else:
            self.wait_for_ajax_idle(timeout=4)

    def resolve_default_parent(self) -> str | None:
        parent = cfg.TEST_PARENT_CATEGORY
        if not parent:
            return None
        rows = self.driver.find_elements(By.CSS_SELECTOR, "#all_doc_list tbody tr.clickie")
        if not rows:
            self.open_root()
            try:
                WebDriverWait(self.driver, 10).until(
                    lambda d: d.find_elements(By.CSS_SELECTOR, "#all_doc_list tbody tr.clickie")
                )
            except TimeoutException:
                return None
            rows = self.driver.find_elements(By.CSS_SELECTOR, "#all_doc_list tbody tr.clickie")
        for row in rows:
            cells = row.find_elements(By.TAG_NAME, "td")
            if not cells:
                continue
            cell_text = cells[0].text.strip()
            if cell_text == parent or cell_text.startswith(f"{parent} ("):
                return parent
        return None

    def expected_full_path(self, name: str) -> str:
        parent = self._item_parents.get(name)
        return f"/{parent}/{name}/" if parent else f"/{name}/"

    def open_deleted_root(self) -> None:
        self.driver.get(cfg.DELETED_ROOT_URL)
        self.wait_for_page_load()
        self.wait_for_ajax_idle(timeout=6)

    def select_tree_item(self, name: str):
        self.wait_for_ajax_idle(timeout=5)
        q = self.xpath_text(name)

        def _find_row(drv):
            rows = [
                r for r in drv.find_elements(By.XPATH, f"//table[@id='all_doc_list']//tbody//tr[contains(., {q})]")
                if r.is_displayed()
            ]
            if rows:
                return rows[0]
            return self.find_by_label(name, slack=60)

        row = WebDriverWait(self.driver, 10).until(_find_row)
        self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", row)
        cells = row.find_elements(By.TAG_NAME, "td")
        target = cells[0] if cells else row
        try:
            ActionChains(self.driver).move_to_element(target).click().perform()
        except Exception:
            self.click(target)
        self.wait_for_ajax_idle(timeout=4)
        return row

    def open_doc_type_metadata(self, doc_type: str) -> None:
        self.open_folder(self._item_parents.get(doc_type))
        row = self.select_tree_item(doc_type)
        cells = row.find_elements(By.TAG_NAME, "td")
        ActionChains(self.driver).double_click(cells[0] if cells else row).perform()
        self.wait_for_ajax_idle(timeout=6)

    def click_more_menu_item(self, item_id_or_label: str) -> None:
        more_btns = self.visible("#more_btn")
        if more_btns:
            menu = self.driver.find_elements(By.ID, "more_btn_dropdown")
            if not menu or not menu[0].is_displayed():
                self.click(more_btns[0])
                self.wait_for_ajax_idle(timeout=3)
        by_id = self.visible(f"#{item_id_or_label}")
        if by_id:
            self.click(by_id[0])
            return
        self.click_label(item_id_or_label)

    
    # Category / Doc-Type CRUD (DMS-TC067, TC069, TC073)
    

    def _submit_add_modal(self, name: str, wanted_txt: str, parent: str | None) -> tuple[bool, str, str]:
        modal_id = "add_new_cat_doc" if parent else "add_parent_new_cat_doc"
        select_id = "cat_doc_field" if parent else "parent_cat_doc_field"

        add_btn = self.wait.until(EC.element_to_be_clickable(self.ADD_BTN))
        self.click(add_btn)
        modal = self.wait.until(EC.visibility_of_element_located((By.ID, modal_id)))
        self.wait_for_ajax_idle(timeout=4)

        self.pick_bootstrap_select(
            select_id,
            wanted_txt,
            root_xpath=f"//div[@id='{modal_id}']",
        )
        chosen = modal.find_element(By.CSS_SELECTOR, f"button[data-id='{select_id}'] .filter-option").text.strip()
        if chosen.lower() != wanted_txt.lower():
            return False, f"could not choose {wanted_txt} in the dropdown (it shows '{chosen}')", ""

        box = modal.find_element(By.CSS_SELECTOR, "input[name='name']")
        box.clear()
        box.send_keys(name)

        save = modal.find_element(By.CSS_SELECTOR, "button[type='submit']")
        ok, message = self.message_after(lambda: self.click(save))
        if ok and name.startswith("AUTO_"):
            self._created_test_items.append((name, parent))
            self._item_parents[name] = parent
        return ok, message, chosen

    def create_top_level_doc_type(self) -> tuple[bool, str]:
        """Create a doc-type via Add modal with explicit bootstrap-select verification (TC067)."""
        name = datetime.now().strftime("AUTO_DT_%H%M%S%f")[:18]
        ok, message = self.create_category(name, "doc-type", parent=None)
        return ok, f"{message} ({name})"

    def create_category(self, name: str, kind: str = "doc-type", parent: str | None = None) -> tuple[bool, str]:
        self.open_folder(None)
        if parent is None:
            parent = self.resolve_default_parent()
        if parent:
            self._enter_folder(parent)
        wanted_txt = "Document" if "doc" in kind.lower() else "Category"
        ok, message, _ = self._submit_add_modal(name, wanted_txt, parent)
        if not ok:
            return False, message
        try:
            self._find_doc_list_row(name)
            return True, message
        except TimeoutException:
            return False, f"{message}, but '{name}' is NOT listed in #all_doc_list"

    def new_doc_type(self, parent: str | None = None) -> str:
        name = datetime.now().strftime("AUTO_DT_%H%M%S%f")[:18]
        ok, message = self.create_category(name, "doc-type", parent)
        if not ok:
            raise SetupError(f"doc-type could not be created ({message})")
        return name

    def new_category(self, parent: str | None = None) -> str:
        name = datetime.now().strftime("AUTO_CAT_%H%M%S%f")[:19]
        ok, message = self.create_category(name, "category", parent)
        if not ok:
            raise SetupError(f"category could not be created ({message})")
        return name

    def rename_item(self, old: str, new: str) -> tuple[bool, str]:
        self.open_folder(self._item_parents.get(old))
        rows_css = "#all_doc_list tbody tr.clickie"
        self.wait.until(lambda d: d.find_elements(By.CSS_SELECTOR, rows_css))
        rows = self.driver.find_elements(By.CSS_SELECTOR, rows_css)
        match = [
            r for r in rows
            if (cell_txt := r.find_element(By.TAG_NAME, "td").text.strip()) == old
            or cell_txt.startswith(f"{old} (")
        ]
        if not match:
            names = [r.find_element(By.TAG_NAME, "td").text.strip() for r in rows][:15]
            raise SetupError(f"'{old}' not found in the list. Items there: {names}")

        self.click(match[0].find_element(By.TAG_NAME, "td"))
        self.wait_for_ajax_idle(timeout=3)
        self.click_more_menu_item("update_btn")
        modal = self.wait.until(
            lambda d: next(
                (
                    m for m in d.find_elements(By.CSS_SELECTOR, "#update_parent_new_cat_doc, #update_new_cat_doc")
                    if m.is_displayed()
                ),
                None,
            )
        )
        self.wait_for_ajax_idle(timeout=3)

        box = modal.find_element(By.CSS_SELECTOR, "input[name='name']")
        shown = (box.get_attribute("value") or "").strip()
        if shown != old:
            return False, f"the Update dialog shows '{shown}', not '{old}' (the wrong row may be selected)"
        box.clear()
        box.send_keys(new)
        button = modal.find_element(By.CSS_SELECTOR, "button[type='submit']")
        ok, message = self.message_after(lambda: self.click(button))
        if not ok:
            return False, message
        if new.startswith("AUTO_"):
            parent = self._item_parents.get(old)
            self._created_test_items.append((new, parent))
            self._item_parents[new] = parent
        try:
            self._find_doc_list_row(new)
            return True, message
        except TimeoutException:
            return False, f"{message}, but renamed item '{new}' is NOT listed in #all_doc_list"

    def delete_category(self, name: str) -> tuple[bool, str]:
        self.open_folder(self._item_parents.get(name))
        self.select_tree_item(name)

        def _action():
            self.click_more_menu_item("delete_btn")
            if not self.confirm("yes", seconds=15):
                raise AssertionError("Confirmation modal did not appear for category deletion")

        ok, message = self.message_after(_action)
        if not ok:
            return False, message

        q = self.xpath_text(name)
        xp = (
            f"//table[@id='all_doc_list']//tr[contains(@class,'clickie')]"
            f"[td[1][normalize-space(.)={q} or starts-with(normalize-space(.), concat({q}, ' ('))]]"
        )
        try:
            WebDriverWait(
                self.driver,
                8,
                ignored_exceptions=(StaleElementReferenceException,),
            ).until(
                lambda d: not any(e.is_displayed() for e in d.find_elements(By.XPATH, xp))
            )
            gone = True
        except TimeoutException:
            gone = False
        return gone, message + ("" if gone else f". '{name}' is STILL listed in #all_doc_list")

    
    # Deleted Categories (DMS-TC075, TC076, TC077, TC078)
    

    def _find_deleted_row(self, name: str, cat_only: bool = False):
        prefix = "//tr[@data-type='cat']" if cat_only else "//tr[contains(@class,'clickie')]"
        xp = f"{prefix}[td[1][normalize-space()={self.xpath_text(name)}]]"
        return next(iter(self.driver.find_elements(By.XPATH, xp)), None)

    def see_deleted_map(self, name: str) -> tuple[bool, str]:
        self.open_deleted_root()
        row = self.wait.until(lambda _d: self._find_deleted_row(name, cat_only=True))
        self.click(row.find_element(By.CSS_SELECTOR, "td.map"))
        shown = self.wait.until(
            lambda d: [a.text.strip() for a in d.find_elements(By.CSS_SELECTOR, "#see_map.in .jstree-anchor") if a.is_displayed()]
        )
        if any(name.lower() in s.lower() for s in shown):
            return True, f"Map of '{name}' is shown"
        return False, f"map opened but showed {shown}, expected '{name}'"

    def restore_deleted_category(self, name: str) -> tuple[bool, str]:
        self.open_deleted_root()
        row = self.wait.until(lambda _d: self._find_deleted_row(name))

        def _action():
            self.click(row.find_element(By.CSS_SELECTOR, "td.restore"))
            if not self.confirm("yes", seconds=15):
                raise AssertionError("Confirmation modal did not appear for category restore")

        ok, message = self.message_after(_action)
        if not ok:
            return False, message

        self.open_folder(self._item_parents.get(name), force_reload=True)
        q = self.xpath_text(name)
        xp = (
            f"//table[@id='all_doc_list']//tr[contains(@class,'clickie')]/td[1]"
            f"[normalize-space(.)={q} or starts-with(normalize-space(.), concat({q}, ' ('))]"
        )
        try:
            self.wait.until(lambda d: [e for e in d.find_elements(By.XPATH, xp) if e.is_displayed()])
            back = True
        except TimeoutException:
            back = False
        return back, f"{message}. '{name}' " + ("is back in Categorization" if back else "is NOT back in Categorization")

    def permanently_delete_category(self, name: str) -> tuple[bool, str]:
        self.open_deleted_root()
        row = self.wait.until(lambda _d: self._find_deleted_row(name))

        def _action():
            self.click(row.find_element(By.CSS_SELECTOR, "td.delete"))
            if not self.confirm("yes", seconds=15):
                raise AssertionError("Confirmation modal did not appear for permanent deletion")

        ok, message = self.message_after(_action)
        if not ok:
            return False, message

        self.open_deleted_root()
        try:
            WebDriverWait(self.driver, 8, poll_frequency=0.15).until(
                lambda d: bool(d.find_elements(By.CSS_SELECTOR, "table tbody tr"))
                or "no data" in self.body_text()
            )
        except TimeoutException:
            pass
        self.wait_for_ajax_idle(timeout=5)
        still_there = self._find_deleted_row(name) is not None
        if not still_there:
            self._created_test_items = [(n, p) for n, p in self._created_test_items if n != name]
        return (not still_there), f"{message}. '{name}' " + (
            "is STILL in the deleted list" if still_there else "is gone from the deleted list"
        )

    def get_deleted_full_path(self, name: str) -> str:
        self.open_deleted_root()
        row = self.wait.until(lambda _d: self._find_deleted_row(name))
        return row.find_elements(By.TAG_NAME, "td")[-1].text.strip()

    
    # Doc-Type Settings: Publish, Groups, Notify (DMS-TC080 - TC084)
    

    def publish_doc_type(self, name: str) -> tuple[bool, str]:
        self.open_folder(self._item_parents.get(name))
        self.select_tree_item(name)

        def _do_publish():
            self.click_more_menu_item("pub_per")
            self.wait.until(EC.visibility_of_element_located((By.ID, "publish_modal")))
            self.pick_bootstrap_select(
                "publish_select",
                "Published",
                root_xpath="//div[@id='publish_modal']",
                timeout=8,
            )
            save = self.wait.until(EC.element_to_be_clickable((By.ID, "save_publish")))
            self.click(save)

        ok, message = self.message_after(_do_publish)
        self.wait_for_ajax_idle(timeout=5)
        self.open_folder(self._item_parents.get(name), force_reload=True)
        row = self._find_doc_list_row(name)
        status = row.find_elements(By.TAG_NAME, "td")[2].text.strip()
        passed = bool(ok) and status == "Published"
        return passed, f"{message} ({name}). Status column shows '{status}'"

    def assign_group(self, name: str, kind: str = "access", preferred_group: str | None = None) -> tuple[bool, str]:
        """Assign an Access or Owner group to `name` and verify the Groups column."""
        select_id = "group_select" if kind == "access" else "owner_group_select"
        options_xpath = f"//div[@id='group_modal']//button[@data-id='{select_id}']/following-sibling::div//ul/li/a"

        self.open_folder(self._item_parents.get(name))
        self.select_tree_item(name)
        self.click_more_menu_item("assign_group")

        toggle = self.wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, f"#group_modal button[data-id='{select_id}']")))
        self.click(toggle)
        options = self.wait.until(
            lambda d: [o for o in d.find_elements(By.XPATH, options_xpath) if o.is_displayed()]
        )
        option = options[0]
        if preferred_group:
            want = preferred_group.strip().lower()
            matched = [o for o in options if want in (o.find_element(By.CSS_SELECTOR, "span.text").text or "").strip().lower()]
            if matched:
                option = matched[0]
        group = option.find_element(By.CSS_SELECTOR, "span.text").text.strip()
        self.click(option)

        # Close dropdown then Save
        self.click(self.driver.find_element(By.CSS_SELECTOR, "#group_modal .modal-title"))
        save = self.wait.until(EC.element_to_be_clickable((By.ID, "save_grp")))
        ok, message = self.message_after(lambda: self.click(save))

        self.wait_for_ajax_idle(timeout=5)
        self.open_folder(self._item_parents.get(name), force_reload=True)
        row = self._find_doc_list_row(name)
        groups = row.find_elements(By.TAG_NAME, "td")[3].text.strip()
        expected = f"{group} (OG)" if kind == "owner" else group
        tokens = [t.strip().lower() for t in re.split(r"[,;\n]+", groups) if t.strip()]
        passed = bool(ok) and (expected.lower() in tokens or expected.lower() in groups.lower())
        return passed, f"{message} ({name}, {kind} group '{group}'). Groups column shows '{groups}'"

    def toggle_notify(self, name: str, expect: str) -> tuple[bool, str]:
        self.open_folder(self._item_parents.get(name))
        self.select_tree_item(name)
        self.click(self.wait.until(EC.element_to_be_clickable(self.MORE_BTN)))
        self.wait_for_ajax_idle(timeout=3)
        button = self.wait.until(EC.element_to_be_clickable((By.ID, "notify-enable")))
        label = " ".join(button.text.split())
        if label.lower() != f"notify {expect.lower()}":
            raise SetupError(f"menu shows '{label}', expected 'Notify {expect.title()}'")
        return self.message_after(lambda: self.click(button))

    def notify_state(self, name: str, reload_folder: bool = True) -> bool | None:
        """Read explicit notification flag from row `data-info` (True/False/None if missing)."""
        self.wait_for_ajax_idle(timeout=5)
        if reload_folder:
            self.open_folder(self._item_parents.get(name), force_reload=True)
        row = self._find_doc_list_row(name)
        info = (row.get_attribute("data-info") or "").replace(" ", "").lower()
        if "notification:true" in info:
            return True
        if "notification:false" in info:
            return False
        return None

    def is_notify_on(self, name: str) -> bool:
        return self.notify_state(name) is True

    
    # Metadata CRUD (DMS-TC085, TC086, TC087)
    
    def next_metadata_order(self) -> int:
        used = []
        for row in self.driver.find_elements(By.CSS_SELECTOR, "tr.clickie[data-type='meta']"):
            cells = row.find_elements(By.TAG_NAME, "td")
            if len(cells) > 2 and cells[2].text.strip().isdigit():
                used.append(int(cells[2].text.strip()))
        return max(used) + 1 if used else 1

    def set_metadata_order(self, order: int) -> None:
        self.driver.execute_script("""
            var s = document.getElementById('meta_order');
            s.value = arguments[0];
            if (window.$ && $.fn.selectpicker) $(s).selectpicker('refresh');
            s.dispatchEvent(new Event('change', {bubbles: true}));
        """, str(order))

    def _type_into_add_meta(self, css: str, text: str) -> None:
        box = self.driver.find_element(By.CSS_SELECTOR, f"{self.ADD_META_MODAL} {css}")
        box.clear()
        box.send_keys(text)

    def create_metadata_string_form(
        self,
        doc_type: str,
        display: str,
        data_type: str = "String",
        dropdown_values: str | None = None,
        already_in_doc_type: bool = False,
    ) -> tuple[bool, str]:
        """Open `doc_type`, fill the Add Meta modal explicitly (`data_type`), Save, and verify."""
        if not already_in_doc_type:
            self.open_doc_type_metadata(doc_type)
        order = self.next_metadata_order()
        self.click(self.wait.until(EC.element_to_be_clickable(self.ADD_BTN)))
        self.wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, self.ADD_META_MODAL)))
        self.wait_for_ajax_idle(timeout=3)

        variable = re.sub(r"[^a-zA-Z0-9_]", "_", display.lower()).strip("_")
        self._type_into_add_meta("input[name='title']", variable)
        self._type_into_add_meta("input[name='displayname']", display)

        self.pick_bootstrap_select(
            "add_meta_type",
            data_type,
            root_xpath="//div[@id='add_new_metafield']",
        )
        self.set_metadata_order(order)

        if self.visible(f"{self.ADD_META_MODAL} input[name='min']"):
            self._type_into_add_meta("input[name='min']", "1")
        if self.visible(f"{self.ADD_META_MODAL} input[name='max']"):
            self._type_into_add_meta("input[name='max']", "50")
        if dropdown_values:
            dd_css = f"{self.ADD_META_MODAL} input[name='default_text'], {self.ADD_META_MODAL} textarea[name='default_text']"
            dd_box = WebDriverWait(self.driver, 6, poll_frequency=0.15).until(
                lambda d: next((el for el in d.find_elements(By.CSS_SELECTOR, dd_css) if el.is_displayed()), None)
            )
            dd_box.clear()
            dd_box.send_keys(dropdown_values)

        save = self.wait.until(EC.element_to_be_clickable((By.ID, "save_metafield")))
        ok, message = self.message_after(lambda: self.click(save))

        q = self.xpath_text(display)
        meta_row_xpath = f"//tr[@data-type='meta' and contains(@class,'clickie')][td[contains(normalize-space(.), {q})]]"
        try:
            WebDriverWait(self.driver, 10, poll_frequency=0.15).until(
                lambda d: any(r.is_displayed() for r in d.find_elements(By.XPATH, meta_row_xpath))
            )
            listed = True
        except TimeoutException:
            listed = False

        if not listed:
            errors = [
                e.text.strip()
                for e in self.driver.find_elements(By.CSS_SELECTOR, f"{self.ADD_META_MODAL} .parsley-errors-list li")
                if e.is_displayed() and e.text.strip()
            ]
            if errors:
                return False, f"meta-data was not created. Form errors: {errors}"
            return False, f"{message} ('{display}' in {doc_type}). Meta field is NOT listed"
        return bool(ok), f"{message} ('{display}' [{data_type}] in {doc_type}). Meta field is listed"

    def create_metadata(
        self,
        doc_type: str,
        display_name: str,
        data_type: str = "String",
        order: int | None = None,
    ) -> tuple[bool, str]:
        dtype_map = {
            "text": "String", "string": "String", "int": "Integer", "integer": "Integer",
            "textarea": "TextArea", "date": "Date", "float": "Float", "dropdown": "DropDown",
        }
        mapped_type = dtype_map.get(data_type.lower(), data_type)
        return self.create_metadata_string_form(doc_type, display_name, data_type=mapped_type)

    def new_metadata(self, doc_type: str, label: str = "Meta", order: int | None = None) -> str:
        display = datetime.now().strftime(f"AUTO {label} %H%M%S%f")[:24]
        ok, message = self.create_metadata(doc_type, display, order=order)
        if not ok:
            raise SetupError(f"meta-data could not be created ({message})")
        return display

    def select_metadata_row(self, display: str) -> None:
        xp = f"//tr[.//td[contains(normalize-space(.), {self.xpath_text(display)})]]"
        row = self.wait.until(
            lambda d: next(iter([r for r in d.find_elements(By.XPATH, xp) if r.is_displayed()]), None)
        )
        self.click(row)
        self.wait_for_ajax_idle(timeout=3)

    def update_metadata_display_name(self, display: str, new_display: str) -> tuple[bool, str]:
        self.select_metadata_row(display)
        self.click_more_menu_item("update_btn")

        box = self.wait.until(
            EC.visibility_of_element_located((By.CSS_SELECTOR, "#update_metafield_modal input[name='displayname']"))
        )
        try:
            WebDriverWait(self.driver, 5).until(lambda _d: (box.get_attribute("value") or "").strip() != "")
        except TimeoutException:
            pass
        box.clear()
        box.send_keys(new_display)
        save = self.wait.until(EC.element_to_be_clickable((By.ID, "update_meta_save")))
        ok, message = self.message_after(lambda: self.click(save))

        q = self.xpath_text(new_display)
        meta_row_xpath = f"//tr[@data-type='meta' and contains(@class,'clickie')][td[contains(normalize-space(.), {q})]]"
        try:
            WebDriverWait(self.driver, 10).until(
                lambda d: any(r.is_displayed() for r in d.find_elements(By.XPATH, meta_row_xpath))
            )
            shown = True
        except TimeoutException:
            shown = False
        passed = bool(ok) and shown
        return passed, f"{message} ('{display}' -> '{new_display}'). " + (
            "New display name is listed" if shown else "New display name is NOT listed"
        )

    def delete_metadata(self, display: str) -> tuple[bool, str]:
        self.select_metadata_row(display)

        def _do_delete():
            self.click_more_menu_item("delete_btn")
            if not self.confirm("yes", seconds=15):
                raise AssertionError("Confirmation modal did not appear for metadata deletion")

        ok, message = self.message_after(_do_delete)
        q = self.xpath_text(display)
        meta_row_xpath = f"//tr[@data-type='meta' and contains(@class,'clickie')][td[contains(normalize-space(.), {q})]]"
        try:
            WebDriverWait(self.driver, 10).until(
                lambda d: not any(r.is_displayed() for r in d.find_elements(By.XPATH, meta_row_xpath))
            )
            removed = True
        except TimeoutException:
            removed = False
        return bool(ok) and removed, message + ("" if removed else f". '{display}' is STILL listed")

    
    # Metadata Uniqueness Rules (DMS-TC090, TC091, TC092)
    

    @staticmethod
    def _field_names(display: str) -> list[str]:
        return [display.lower(), re.sub(r"[^a-zA-Z0-9_]", "_", display.lower()).strip("_")]

    def open_uniqueness_modal(self) -> None:
        self.click_more_menu_item("doc_uniqueness_btn")
        self.wait.until(EC.visibility_of_element_located((By.ID, "doc_uniqueness_modal")))
        self.wait.until(lambda d: d.find_elements(By.CSS_SELECTOR, f"#{self.UNIQUENESS_BUILDER} select"))

    def mark_unique_field(self, display: str, used: tuple[str, ...] = ()) -> None:
        used_names = [name for field in used for name in self._field_names(field)]
        if not self.driver.execute_script(
            self._PICK_UNIQUE_FIELD_JS, self._field_names(display), used_names, self.UNIQUENESS_BUILDER
        ):
            raise SetupError(f"field '{display}' was not found in the uniqueness builder")

    def add_uniqueness_operator(self, operator: str) -> None:
        parts = f"#{self.UNIQUENESS_BUILDER} button, #{self.UNIQUENESS_BUILDER} a, #{self.UNIQUENESS_BUILDER} label, #{self.UNIQUENESS_BUILDER} li, #{self.UNIQUENESS_BUILDER} span"
        for item in self.visible(parts):
            if item.text.strip().lower() == operator.lower():
                self.click(item)
                self.wait_for_ajax_idle(timeout=3)
                return
        for item in self.visible(f"#{self.UNIQUENESS_BUILDER} button, #{self.UNIQUENESS_BUILDER} a"):
            if re.search(r"add|\+", item.text.lower() + " " + (item.get_attribute("class") or "").lower()):
                self.click(item)
                self.wait_for_ajax_idle(timeout=3)
                break
        self.driver.execute_script(self._SET_UNIQUE_OP_JS, operator.lower(), self.UNIQUENESS_BUILDER)

    def setup_uniqueness_doc_type(self, operator: str | None = None) -> tuple[str, list[str]]:
        """Create a doc-type with 1 or 2 metadata fields, configure Uniqueness Check, and publish."""
        doc_type = self.new_doc_type()
        fields = [self.new_metadata(doc_type, "One")]
        if operator is not None:
            fields.append(self.new_metadata(doc_type, "Two"))

        try:
            self.open_uniqueness_modal()
            self.mark_unique_field(fields[0])
            if operator is not None:
                self.add_uniqueness_operator(operator)
                self.mark_unique_field(fields[1], used=(fields[0],))
            save = self.driver.find_element(By.ID, "doc_uniqueness_save")
            ok, message = self.message_after(lambda: self.click(save))
        except Exception as exc:
            raise SetupError(f"uniqueness check setup failed ({type(exc).__name__}: {exc})") from exc

        if not ok:
            raise SetupError(f"uniqueness check could not be saved ({message})")

        ok_pub, msg_pub = self.publish_doc_type(doc_type)
        if not ok_pub:
            raise SetupError(f"doc-type could not be published ({msg_pub})")
        return doc_type, fields

    def cleanup_created_items(self) -> None:
        """Delete any temporary AUTO_* categories/doc-types created during this test session."""
        if not self._created_test_items:
            return
        items = [
            (name, parent)
            for name, parent in dict.fromkeys(self._created_test_items)
            if name.startswith("AUTO_")
        ]
        self._created_test_items.clear()
        if not items:
            return
        try:
            if not cfg.same_base_url(self.driver.current_url or "", cfg.BASE_URL):
                self.open_root()
            self.driver.set_script_timeout(30)
            result = self.driver.execute_async_script("""
                var cb = arguments[arguments.length - 1];
                var pairs = arguments[0];
                function getCookie(n) {
                    var m = document.cookie.match(new RegExp('(?:^|; )' + n + '=([^;]*)'));
                    return m ? decodeURIComponent(m[1]) : '';
                }
                var el = document.querySelector('input[name="csrfmiddlewaretoken"]');
                var csrf = (el && el.value) || getCookie('csrftoken') || '';
                var targetNames = new Set(pairs.map(p => p[0]));
                var parentNames = Array.from(new Set(pairs.map(p => p[1]).filter(Boolean)));
                var errors = [];
                (async () => {
                    try {
                        var roots = await fetch('/api/v1/dms/categorization/root/').then(r => r.json());
                        var candidates = roots.filter(r => targetNames.has(r.name));
                        for (var pname of parentNames) {
                            var parentRow = roots.find(r => r.name === pname);
                            if (parentRow) {
                                var detail = await fetch('/api/v1/dms/categorization/category/' + parentRow.id + '/').then(r => r.json());
                                (detail.children || []).forEach(ch => {
                                    if (targetNames.has(ch.name)) candidates.push(ch);
                                });
                            }
                        }
                        for (var item of candidates) {
                            try {
                                var r1 = await fetch('/api/v1/dms/categorization/category/' + item.id + '/', {
                                    method: 'DELETE',
                                    headers: {'X-CSRFToken': csrf, 'Content-Type': 'application/x-www-form-urlencoded'},
                                    body: 'csrfmiddlewaretoken=' + encodeURIComponent(csrf)
                                });
                                if (!r1.ok) errors.push('DELETE ' + item.id + ':' + r1.status);
                            } catch (e) { errors.push('DELETE ' + item.id + ':' + e); }
                        }
                        var deleted = await fetch('/api/v1/dms/categorization/category/deleted_category/').then(r => r.json());
                        for (var d of (Array.isArray(deleted) ? deleted : [])) {
                            if (targetNames.has(d.name)) {
                                try {
                                    var r2 = await fetch('/api/v1/dms/categorization/category/permanent_deleted_category/', {
                                        method: 'POST',
                                        headers: {'X-CSRFToken': csrf, 'Content-Type': 'application/json; charset=utf-8'},
                                        body: JSON.stringify({id: d.id})
                                    });
                                    if (!r2.ok) errors.push('PERM ' + d.id + ':' + r2.status);
                                } catch (e) { errors.push('PERM ' + d.id + ':' + e); }
                            }
                        }
                    } catch (e) { errors.push(String(e)); }
                    cb({ok: errors.length === 0, errors: errors});
                })();
            """, [list(pair) for pair in items])
            if isinstance(result, dict) and not result.get("ok"):
                print(f"   [Warning] categorization cleanup non-OK: {result.get('errors')}")
        except Exception as exc:
            print(f"   [Warning] categorization cleanup error: {exc}")
