"""Page Object for Application Summary tabs and details (WF-TC208 to WF-TC215)."""
from __future__ import annotations

from pathlib import Path

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement

from .base_page import BasePage


class CaseSummaryPage(BasePage):
    """Encapsulates fast atomic-JS interactions across Application Summary tabs."""

    TAB_LINKS_SELECTOR = ".nav-tabs a, ul.nav li a, [role='tab'], .tab-header a"
    ACTIVE_TAB_PANE_SELECTOR = ".tab-pane.active, .tab-content > .active, [role='tabpanel']:not([hidden])"
    ATTACHMENT_LINK_SELECTOR = "tbody a[href], .attachment-item a, .file-link, a[href*='/media/'], button[data-url]"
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
        """Click the summary tab matching `tab_name` (supports Query/Queries aliases) and return its pane."""
        target = self.normalize(tab_name)
        aliases = {target}
        if target in ("query", "queries"):
            aliases.update(("query", "queries"))
        elif target in ("uploaded document", "uploaded documents"):
            aliases.update(("uploaded document", "uploaded documents"))
        elif target in ("generated document", "generated documents"):
            aliases.update(("generated document", "generated documents"))

        last_exc: Exception | None = None
        for _attempt in range(2):
            try:
                self.wait_for_page_load()
                tabs = self.visible_elements(By.CSS_SELECTOR, self.TAB_LINKS_SELECTOR)
                matched = None
                for tab in tabs:
                    txt = self.normalize(tab.text)
                    if txt in aliases or any(a in txt for a in aliases):
                        matched = tab
                        break
                if matched is None:
                    raise LookupError(f"Summary tab '{tab_name}' was not found.")

                pane_id = ""
                href = (matched.get_attribute("href") or "").strip()
                if "#" in href:
                    pane_id = "#" + href.split("#", 1)[1].strip()
                self.click(matched)
                self.wait_for_ajax_idle(timeout=8)

                for css in (pane_id, self.TAB_PANE_CSS_MAP.get(target, "")):
                    if css and css != "#":
                        try:
                            direct = self.fast_wait(4).until(
                                lambda _d, c=css: self.visible_elements(By.CSS_SELECTOR, c) or False
                            )
                            if direct:
                                return direct[0]
                        except TimeoutException:
                            pass

                panes = self.visible_elements(By.CSS_SELECTOR, self.ACTIVE_TAB_PANE_SELECTOR)
                return panes[-1] if panes else self.driver.find_element(*self.BODY_LOCATOR)
            except (StaleElementReferenceException, WebDriverException) as exc:
                last_exc = exc
                self.wait_for_page_load()
        if last_exc:
            raise last_exc
        raise LookupError(f"Summary tab '{tab_name}' could not be opened.")

    def _read_pane_items_js(self, pane: WebElement, item_css: str) -> list[str]:
        """Extract visible item texts (or fallback lines) from a tab pane in 1 atomic JS call."""
        for _ in range(2):
            try:
                items = self.driver.execute_script(
                    """
                    var pane = arguments[0], sel = arguments[1];
                    if (!pane) return [];
                    var out = [];
                    var nodes = pane.querySelectorAll(sel);
                    for (var i = 0; i < nodes.length; i++) {
                        var el = nodes[i];
                        if (!el.getClientRects().length) continue;
                        var st = window.getComputedStyle(el);
                        if (!st || st.display === 'none' || st.visibility === 'hidden') continue;
                        var txt = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
                        if (txt) out.push(txt);
                    }
                    if (out.length) return out;
                    var raw = (pane.innerText || pane.textContent || '').trim();
                    return raw ? raw.split(/\\r?\\n/).map(function(s){ return s.trim(); }).filter(Boolean) : [];
                    """,
                    pane,
                    item_css,
                )
                return list(items or [])
            except (StaleElementReferenceException, WebDriverException):
                self.wait_for_ajax_idle(timeout=4)
        return []

    def _active_pane_text(self, tab_name: str) -> str:
        pane = self.open_tab(tab_name)
        try:
            return str(
                self.driver.execute_script(
                    "return arguments[0] ? (arguments[0].innerText || arguments[0].textContent || '').trim() : '';",
                    pane,
                )
                or ""
            )
        except WebDriverException:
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
            el for el in self.visible_elements(By.CSS_SELECTOR, self.ATTACHMENT_LINK_SELECTOR, root=pane)
            if (el.text.strip() or el.get_attribute("href"))
        ]

    def get_uploaded_documents(self) -> list[str]:
        return [
            el.text.strip() or (el.get_attribute("href") or "")
            for el in self._list_document_links("Uploaded Document")
        ]

    def open_uploaded_document(self, download_dir: Path, index: int = 0) -> dict[str, object]:
        links = self._list_document_links("Uploaded Document")
        if index >= len(links):
            raise AssertionError("No uploaded document attachment link is available to open.")
        download_dir.mkdir(parents=True, exist_ok=True)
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

        dl_name = downloaded.name if downloaded else None
        if downloaded and downloaded.is_file():
            try:
                downloaded.unlink()
            except OSError:
                pass
        return {
            "opened_tab": False,
            "url": "",
            "downloaded_file": dl_name,
        }

    def get_generated_document_entries(self) -> list[dict[str, str]]:
        """Return structured metadata for rows in the Generated Documents tab in 1 atomic JS call."""
        pane = self.open_tab("Generated Document")
        raw = self.driver.execute_script(
            """
            var pane = arguments[0];
            if (!pane) return [];
            var out = [];
            var trs = pane.querySelectorAll('#generated_doc_body tr, tbody tr');
            for (var i = 0; i < trs.length; i++) {
                var tr = trs[i];
                if (!tr.getClientRects().length) continue;
                var link = tr.querySelector('a[href]');
                if (!link || !link.getClientRects().length) continue;
                var tds = tr.querySelectorAll('td');
                out.push({
                    name: (link.textContent || '').trim(),
                    href: (link.getAttribute('href') || '').trim(),
                    task: tds.length > 2 ? (tds[2].textContent || '').trim() : '',
                    date: tds.length > 3 ? (tds[3].textContent || '').trim() : ''
                });
            }
            return out;
            """,
            pane,
        )
        return list(raw or [])

    def get_generated_documents(self) -> list[str]:
        entries = self.get_generated_document_entries()
        if entries:
            return [e["name"] or e["href"] for e in entries]
        return [
            el.text.strip() or (el.get_attribute("href") or "")
            for el in self._list_document_links("Generated Document")
        ]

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
        return self._read_pane_items_js(pane, "tbody tr, .process-map-step, .timeline-item, .card")

    def assert_process_flowchart_visible(self) -> dict[str, object]:
        pane = self.open_tab("Process Flowchart")
        try:
            self.fast_wait(10).until(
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
        return self._read_pane_items_js(pane, "tbody tr, .comment-item, .media, li")

    def get_queries(self) -> list[str]:
        pane = self.open_tab("Queries")
        return self._read_pane_items_js(pane, "tbody tr, .query-item, .thread-item, .card, li")
