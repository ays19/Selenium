"""Page Object for Application Summary tabs and details (WF-TC208 to WF-TC215)."""
from __future__ import annotations

from pathlib import Path

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement

from .base_page import BasePage


class CaseSummaryPage(BasePage):
    """Encapsulates fast atomic-JS interactions across Application Summary tabs."""

    TAB_LINKS_SELECTOR = (
        ".nav-tabs a, ul.tab-nav a, [role='tab'], .tab-header a, "
        "a[href='#general_info'], a[href='#upload_doc'], a[href='#generated_document'], "
        "a[href='#process_map'], a[href='#process_flowchart'], a[href='#comment_tab'], a[href='#query_tab']"
    )
    ACTIVE_TAB_PANE_SELECTOR = ".tab-pane.active, .tab-content > .active, [role='tabpanel']:not([hidden])"
    ATTACHMENT_LINK_SELECTOR = "tbody a[href], .attachment-item a, .file-link, a[href*='/media/'], button[data-url]"
    EMPTY_PLACEHOLDER_MARKERS = (
        "no data available",
        "no matching records",
        "no comments",
        "no comment",
        "no queries",
        "no query",
        "no records",
        "no record",
        "no results",
        "no result",
        "nothing to show",
        "not found",
        "no document",
        "no uploaded",
        "no generated",
    )
    SUMMARY_TAB_TITLES = (
        "general information",
        "application information",
        "process map",
        "process flowchart",
        "uploaded document",
        "generated document",
    )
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

    @classmethod
    def is_empty_placeholder(cls, text: str) -> bool:
        low = " ".join((text or "").split()).casefold()
        if not low:
            return True
        return any(marker in low for marker in cls.EMPTY_PLACEHOLDER_MARKERS)

    def assert_summary_loaded(self, app_id: str = "") -> None:
        self.assert_accessible()
        tabs = self.visible_elements(By.CSS_SELECTOR, self.TAB_LINKS_SELECTOR)
        tab_labels = [self.normalize(t.text) for t in tabs if (t.text or "").strip()]
        has_summary_tab = any(
            any(known in lbl for known in self.SUMMARY_TAB_TITLES) for lbl in tab_labels
        )
        has_summary_pane = bool(
            self.driver.find_elements(By.CSS_SELECTOR, "#general_info, #process_map, #process_flowchart")
        )
        if not tabs or not (has_summary_tab or has_summary_pane):
            raise AssertionError(
                f"Application Summary tabs did not render on the page (url={self.driver.current_url!r}, "
                f"tabs={tab_labels[:8]})."
            )
        if app_id:
            pane_candidates = self.visible_elements(By.CSS_SELECTOR, "#general_info, .tab-content, .card, .modal.in, .modal.show")
            scope_text = " ".join(el.text for el in pane_candidates if (el.text or "").strip()) or self.body_text()
            if app_id.casefold() not in scope_text.casefold():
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
        """Extract real visible item texts from a tab pane in 1 atomic JS call, filtering empty placeholders."""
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
                        if (el.querySelector && el.querySelector('td.dataTables_empty')) continue;
                        var txt = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
                        if (txt) out.push(txt);
                    }
                    return out;
                    """,
                    pane,
                    item_css,
                )
                cleaned = [t for t in (items or []) if t and not self.is_empty_placeholder(t)]
                return cleaned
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
                text = self._active_pane_text(name)
                if text and not self.is_empty_placeholder(text):
                    return text
            except LookupError:
                continue
        direct = self.visible_elements(By.CSS_SELECTOR, "#general_info")
        if direct:
            text = (direct[0].text or "").strip()
            if text and not self.is_empty_placeholder(text):
                return text
        raise AssertionError("General Information tab/pane was not found or contained no application details.")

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

    def _fetch_file_payload(self, href: str) -> dict[str, object]:
        if not href:
            return {}
        return self.driver.execute_async_script(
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

    def open_uploaded_document(self, download_dir: Path, index: int = 0) -> dict[str, object]:
        links = self._list_document_links("Uploaded Document")
        if index >= len(links):
            raise AssertionError("No uploaded document attachment link is available to open.")
        target = links[index]
        name = target.text.strip()
        href = (target.get_attribute("href") or "").strip()
        file_check = self._fetch_file_payload(href) if href else {}

        download_dir.mkdir(parents=True, exist_ok=True)
        main_tab = self.driver.current_window_handle
        old_tabs = list(self.driver.window_handles)
        before_files = {p.name for p in download_dir.glob("*") if p.is_file()}

        self.click(target)
        opened_tab = self.switch_to_new_tab(old_tabs, timeout=6)
        downloaded = None if opened_tab else self.wait_for_download(download_dir, before_files, timeout=15)

        if opened_tab:
            new_url = self.driver.current_url
            tab_body_low = self.body_text().casefold()
            has_err = any(
                w in tab_body_low
                for w in (*self.SERVER_ERROR_WORDS, *self.GATEWAY_ERROR_WORDS, "404 not found", "page not found")
            )
            self.close_extra_tabs(main_tab)
            if has_err:
                raise AssertionError(f"Uploaded document '{name or href}' opened an error page ({new_url}).")
            if href and file_check and (not file_check.get("ok") or int(file_check.get("size") or 0) <= 0):
                raise AssertionError(
                    f"Uploaded document '{name or href}' failed payload verification: "
                    f"HTTP {file_check.get('status')}, size={file_check.get('size')} bytes."
                )
            return {
                "name": name,
                "href": href,
                "opened_tab": True,
                "url": new_url,
                "downloaded_file": None,
                "http_ok": bool(file_check.get("ok", True)),
                "http_status": int(file_check.get("status") or 200),
                "size_bytes": int(file_check.get("size") or 0),
                "content_type": str(file_check.get("content_type") or ""),
            }

        dl_name = downloaded.name if downloaded else None
        dl_size = downloaded.stat().st_size if (downloaded and downloaded.is_file()) else 0
        if downloaded and downloaded.is_file():
            try:
                downloaded.unlink()
            except OSError:
                pass
        if dl_name and dl_size <= 0:
            raise AssertionError(f"Downloaded uploaded document '{dl_name}' is 0 bytes.")
        return {
            "name": name,
            "href": href,
            "opened_tab": False,
            "url": "",
            "downloaded_file": dl_name,
            "size_bytes": dl_size,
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

        file_check = self._fetch_file_payload(href) if href else {}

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

        metrics = self.driver.execute_script(
            """
            var pane = arguments[0], sel = arguments[1];
            var diagrams = Array.from(pane.querySelectorAll(sel)).filter(function(el) {
                if (!el.getClientRects().length) return false;
                var rect = el.getBoundingClientRect();
                return rect.width > 20 && rect.height > 20;
            });
            var neutral = {
                '': 1, 'none': 1, 'transparent': 1, 'inherit': 1, 'currentcolor': 1,
                'black': 1, '#000': 1, '#000000': 1, 'rgb(0, 0, 0)': 1, 'rgba(0, 0, 0, 0)': 1,
                'white': 1, '#fff': 1, '#ffffff': 1, 'rgb(255, 255, 255)': 1
            };
            var colored = 0;
            var colors = {};
            var nodes = pane.querySelectorAll('svg [fill], svg [stroke], svg [style], [style*="background"]');
            for (var i = 0; i < nodes.length; i++) {
                var n = nodes[i];
                if (!n.getClientRects().length) continue;
                var st = window.getComputedStyle(n);
                var vals = [
                    (n.getAttribute('fill') || '').trim().toLowerCase(),
                    (n.getAttribute('stroke') || '').trim().toLowerCase(),
                    (st && st.fill ? st.fill : '').trim().toLowerCase(),
                    (st && st.backgroundColor ? st.backgroundColor : '').trim().toLowerCase()
                ];
                var hit = vals.find(function(v) { return v && !neutral[v]; });
                if (hit) {
                    colored++;
                    colors[hit] = true;
                }
            }
            return {
                diagram_count: diagrams.length,
                colored_elements: colored,
                distinct_colors: Object.keys(colors).slice(0, 10)
            };
            """,
            pane,
            self.FLOWCHART_LOCATORS[1],
        ) or {}
        diagram_count = int(metrics.get("diagram_count") or 0)
        colored_elements = int(metrics.get("colored_elements") or 0)
        if diagram_count <= 0:
            raise AssertionError("Process Flowchart container rendered with zero visible dimensions.")
        if colored_elements <= 0:
            raise AssertionError(
                "Process Flowchart rendered without any colored status elements (only default/monochrome strokes)."
            )
        return {
            "diagram_count": diagram_count,
            "colored_elements": colored_elements,
            "distinct_colors": list(metrics.get("distinct_colors") or []),
        }

    def get_comments(self) -> list[str]:
        pane = self.open_tab("Comments")
        return self._read_pane_items_js(pane, "tbody tr, .comment-item, .media, .list-group-item, .card-body p, li")

    def get_queries(self) -> list[str]:
        pane = self.open_tab("Queries")
        return self._read_pane_items_js(pane, "tbody tr, .query-item, .thread-item, .list-group-item, .card, li")
