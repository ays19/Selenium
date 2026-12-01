"""Page Object for Application Summary tabs and details (WF-TC208 to WF-TC215, WF-TC241-242)."""
from __future__ import annotations

from pathlib import Path

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import WebDriverWait

from .base_page import BasePage


class CaseSummaryPage(BasePage):
    """Encapsulates interactions across Application Summary tabs."""

    TAB_LINKS_SELECTOR = ".nav-tabs a, ul.nav li a, [role='tab'], .tab-header a"
    ACTIVE_TAB_PANE_SELECTOR = ".tab-pane.active, .tab-content > .active, [role='tabpanel']:not([hidden])"
    ATTACHMENT_LINK_SELECTOR = "tbody a[href], .attachment-item a, .file-link, a[href*='/media/'], button[data-url]"
    GENERATED_DOC_ROWS_LOCATOR = (By.CSS_SELECTOR, "#generated_doc_body tr")
    TAB_PANE_CSS_MAP = {
        "general information": "#general_info",
        "application information": "#general_info",
        "uploaded document": "#upload_doc",
        "uploaded documents": "#upload_doc",
        "generated document": "#generated_document",
        "generated documents": "#generated_document",
        "process map": "#process_map",
        "process flowchart": "#process_flowchart",
        "comments": "#comment_tab",
        "query": "#query_tab",
        "queries": "#query_tab",
    }
    FLOWCHART_LOCATORS = (
        By.CSS_SELECTOR,
        "svg, canvas, .flowchart, #flowchart, .mermaid, .jsplumb-connector, .diagram-container",
    )

    def assert_summary_loaded(self, app_id: str = "") -> None:
        self.assert_accessible()
        tabs = self.visible_elements(By.CSS_SELECTOR, self.TAB_LINKS_SELECTOR)
        if not tabs:
            raise AssertionError("Application Summary tabs did not render on the page.")
        if app_id and app_id.casefold() not in self.body_text().casefold():
            raise AssertionError(f"Application Summary does not show expected App ID '{app_id}'.")

    def open_tab(self, tab_name: str) -> WebElement:
        target = self.normalize(tab_name)
        tabs = self.visible_elements(By.CSS_SELECTOR, self.TAB_LINKS_SELECTOR)
        matched = None
        for tab in tabs:
            txt = self.normalize(tab.text)
            if txt == target or target in txt:
                matched = tab
                break
        if matched is None:
            raise LookupError(f"Summary tab '{tab_name}' was not found.")
        pane_id = ""
        href = (matched.get_attribute("href") or "").strip()
        if "#" in href:
            pane_id = "#" + href.split("#", 1)[1].strip()
        self.click(matched)
        self.wait_for_ajax_idle()

        for css in (pane_id, self.TAB_PANE_CSS_MAP.get(target, "")):
            if css and css != "#":
                direct = self.visible_elements(By.CSS_SELECTOR, css)
                if direct:
                    return direct[0]

        panes = self.visible_elements(By.CSS_SELECTOR, self.ACTIVE_TAB_PANE_SELECTOR)
        return panes[-1] if panes else self.driver.find_element(*self.BODY_LOCATOR)

    def _active_pane_text(self, tab_name: str) -> str:
        pane = self.open_tab(tab_name)
        return pane.text.strip()

    def get_general_information(self) -> str:
        for name in ("General Information", "Application Information"):
            try:
                return self._active_pane_text(name)
            except LookupError:
                continue
        return self.body_text().strip()

    def _list_document_links(self, tab_name: str) -> list[WebElement]:
        pane = self.open_tab(tab_name)
        return [
            el for el in pane.find_elements(By.CSS_SELECTOR, self.ATTACHMENT_LINK_SELECTOR)
            if el.is_displayed() and (el.text.strip() or el.get_attribute("href"))
        ]

    def get_uploaded_documents(self) -> list[str]:
        return [el.text.strip() or (el.get_attribute("href") or "") for el in self._list_document_links("Uploaded Document")]

    def open_uploaded_document(self, download_dir: Path, index: int = 0) -> dict[str, object]:
        links = self._list_document_links("Uploaded Document")
        if index >= len(links):
            raise AssertionError("No uploaded document attachment link is available to open.")
        main_tab = self.driver.current_window_handle
        old_tabs = list(self.driver.window_handles)
        before_files = {p.name for p in download_dir.glob("*") if p.is_file()}

        self.click(links[index])
        opened_tab = self.switch_to_new_tab(old_tabs, timeout=6)
        downloaded = None if opened_tab else self.wait_for_download(download_dir, before_files, timeout=15)

        if opened_tab:
            new_url = self.driver.current_url
            self.close_extra_tabs(main_tab)
            return {"opened_tab": True, "url": new_url, "downloaded_file": None}

        return {
            "opened_tab": False,
            "url": "",
            "downloaded_file": str(downloaded) if downloaded else None,
        }

    def get_generated_document_entries(self) -> list[dict[str, str]]:
        """Return structured metadata for rows in the Generated Documents tab."""
        pane = self.open_tab("Generated Document")
        entries: list[dict[str, str]] = []
        rows = pane.find_elements(By.CSS_SELECTOR, "#generated_doc_body tr, tbody tr")
        for tr in rows:
            if not tr.is_displayed():
                continue
            links = [a for a in tr.find_elements(By.CSS_SELECTOR, "a[href]") if a.is_displayed()]
            if not links:
                continue
            cells = [td.text.strip() for td in tr.find_elements(By.TAG_NAME, "td")]
            entries.append(
                {
                    "name": links[0].text.strip(),
                    "href": (links[0].get_attribute("href") or "").strip(),
                    "task": cells[2] if len(cells) > 2 else "",
                    "date": cells[3] if len(cells) > 3 else "",
                }
            )
        return entries

    def get_generated_documents(self) -> list[str]:
        entries = self.get_generated_document_entries()
        if entries:
            return [e["name"] or e["href"] for e in entries]
        return [el.text.strip() or (el.get_attribute("href") or "") for el in self._list_document_links("Generated Document")]

    def open_generated_document(self, index: int = 0) -> dict[str, object]:
        """Click the generated document at `index`, verify new tab + HTTP 200 payload, and return details."""
        links = self._list_document_links("Generated Document")
        if index >= len(links):
            raise AssertionError("No generated document attachment link is available to open.")
        target = links[index]
        name = target.text.strip()
        href = (target.get_attribute("href") or "").strip()

        file_check: dict[str, object] = {}
        if href:
            file_check = self.driver.execute_async_script(
                r"""
                var url = arguments[0];
                var cb = arguments[arguments.length - 1];
                fetch(url, {credentials: 'same-origin'}).then(function(resp) {
                    var ct = resp.headers.get('content-type') || '';
                    return resp.arrayBuffer().then(function(buf) {
                        var bytes = new Uint8Array(buf);
                        var head = '';
                        for (var i = 0; i < Math.min(8, bytes.length); i++) {
                            head += String.fromCharCode(bytes[i]);
                        }
                        cb({ok: resp.ok, status: resp.status, content_type: ct, size: bytes.length, header: head});
                    });
                }).catch(function(err) {
                    cb({ok: false, status: 0, error: String(err)});
                });
                """,
                href,
            ) or {}

        main_tab = self.driver.current_window_handle
        old_tabs = list(self.driver.window_handles)
        self.click(target)
        opened_tab = self.switch_to_new_tab(old_tabs, timeout=8)
        tab_url = ""
        tab_content_type = ""
        if opened_tab:
            tab_url = self.driver.current_url or ""
            try:
                tab_content_type = str(self.driver.execute_script("return document.contentType || '';") or "")
            except Exception:
                tab_content_type = ""
            self.close_extra_tabs(main_tab)

        return {
            "name": name,
            "href": href,
            "opened_tab": opened_tab,
            "tab_url": tab_url,
            "tab_content_type": tab_content_type,
            "http_ok": bool(file_check.get("ok")),
            "http_status": file_check.get("status", 0),
            "content_type": str(file_check.get("content_type") or tab_content_type),
            "size_bytes": int(file_check.get("size") or 0),
            "header": str(file_check.get("header") or ""),
        }

    def get_process_map_rows(self) -> list[str]:
        pane = self.open_tab("Process Map")
        rows = [
            tr.text.strip()
            for tr in pane.find_elements(By.CSS_SELECTOR, "tbody tr, .process-map-step, .timeline-item, .card")
            if tr.is_displayed() and tr.text.strip()
        ]
        if rows:
            return rows
        text = pane.text.strip()
        return [line.strip() for line in text.splitlines() if line.strip()]

    def has_auto_escalation_entry(self) -> bool:
        rows = self.get_process_map_rows()
        joined = "\n".join(rows).casefold()
        return "escalat" in joined

    def assert_process_flowchart_visible(self) -> dict[str, object]:
        pane = self.open_tab("Process Flowchart")
        try:
            WebDriverWait(self.driver, 10).until(
                lambda _d: bool(self.visible_elements(*self.FLOWCHART_LOCATORS, root=pane))
            )
        except TimeoutException as exc:
            raise AssertionError("Process Flowchart diagram did not render inside the tab.") from exc

        diagrams = self.visible_elements(*self.FLOWCHART_LOCATORS, root=pane)
        colored_nodes = pane.find_elements(
            By.CSS_SELECTOR,
            "svg [fill]:not([fill='none']), svg [stroke]:not([stroke='none']), [style*='background-color']",
        )
        return {
            "diagram_count": len(diagrams),
            "colored_elements": len(colored_nodes),
        }

    def get_comments(self) -> list[str]:
        pane = self.open_tab("Comments")
        items = [
            el.text.strip()
            for el in pane.find_elements(By.CSS_SELECTOR, "tbody tr, .comment-item, .media, li")
            if el.is_displayed() and el.text.strip()
        ]
        if items:
            return items
        text = pane.text.strip()
        return [line.strip() for line in text.splitlines() if line.strip()]

    def get_queries(self) -> list[str]:
        pane = self.open_tab("Queries")
        items = [
            el.text.strip()
            for el in pane.find_elements(By.CSS_SELECTOR, "tbody tr, .query-item, .thread-item, .card, li")
            if el.is_displayed() and el.text.strip()
        ]
        if items:
            return items
        text = pane.text.strip()
        return [line.strip() for line in text.splitlines() if line.strip()]
