"""Allure 2 reporter adapter for the custom Selenium Workflow suite (no pytest)."""
from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import traceback
from typing import Any, Iterator

from allure_commons import plugin_manager
from allure_commons.lifecycle import AllureLifecycle
from allure_commons.logger import AllureFileLogger
from allure_commons.model2 import Label, Link, StatusDetails
from allure_commons.types import AttachmentType
from allure_commons.utils import now, uuid4


_LOGGERS: dict[str, AllureFileLogger] = {}


def _logger_for(results_dir: Path) -> AllureFileLogger:
    key = str(results_dir.resolve())
    if key not in _LOGGERS:
        results_dir.mkdir(parents=True, exist_ok=True)
        logger = AllureFileLogger(str(results_dir), clean=False)
        plugin_name = f"workflow-allure-file-logger-{abs(hash(key))}"
        if plugin_manager.get_plugin(plugin_name) is None:
            plugin_manager.register(logger, name=plugin_name)
        _LOGGERS[key] = logger
    return _LOGGERS[key]


class AllureReporter:
    """Writes Allure 2 results with nested steps using allure-python-commons."""

    def __init__(self, results_dir: Path):
        self.results_dir = results_dir
        _logger_for(results_dir)
        self.lifecycle = AllureLifecycle()
        self.test_uuid: str | None = None
        self._step_stack: list[str] = []

    def start_test(
        self,
        test_id: str,
        title: str,
        feature: str,
        description: str,
        url: str = "",
    ) -> None:
        self.test_uuid = uuid4()
        self._step_stack.clear()
        with self.lifecycle.schedule_test_case(self.test_uuid) as result:
            result.name = f"{test_id} - {title}"
            result.fullName = f"Workflow.{feature}.{test_id}"
            result.testCaseId = test_id
            result.description = description
            result.start = now()
            result.labels.extend([
                Label(name="suite", value="Workflow"),
                Label(name="feature", value=feature),
                Label(name="parentSuite", value="Robo2mation"),
                Label(name="framework", value="custom-selenium"),
            ])
            if url:
                result.links.append(Link(name="Workflow page", url=url, type="link"))

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        if not self.test_uuid:
            raise RuntimeError("Allure test has not been started.")
        parent_uuid = self._step_stack[-1] if self._step_stack else self.test_uuid
        step_uuid = uuid4()
        with self.lifecycle.start_step(parent_uuid=parent_uuid, uuid=step_uuid) as step_result:
            step_result.name = name
            step_result.start = now()
            self._step_stack.append(step_uuid)
            try:
                yield
                step_result.status = "passed"
            except AssertionError as exc:
                step_result.status = "failed"
                step_result.statusDetails = StatusDetails(
                    message=str(exc), trace=traceback.format_exc()
                )
                raise
            except Exception as exc:
                step_result.status = "broken"
                step_result.statusDetails = StatusDetails(
                    message=str(exc), trace=traceback.format_exc()
                )
                raise
            finally:
                if self._step_stack and self._step_stack[-1] == step_uuid:
                    self._step_stack.pop()
                elif step_uuid in self._step_stack:
                    self._step_stack.remove(step_uuid)
                step_result.stop = now()
                self.lifecycle.stop_step(uuid=step_uuid)

    def _active_parent_uuid(self) -> str | None:
        if self._step_stack:
            return self._step_stack[-1]
        return self.test_uuid

    def attach_file(self, path: Path, name: str, attachment_type: AttachmentType) -> None:
        parent_uuid = self._active_parent_uuid()
        if parent_uuid and path.is_file():
            self.lifecycle.attach_file(
                uuid4(),
                str(path),
                name=name,
                attachment_type=attachment_type,
                parent_uuid=parent_uuid,
            )

    def attach_text(self, body: str, name: str) -> None:
        parent_uuid = self._active_parent_uuid()
        if parent_uuid:
            self.lifecycle.attach_data(
                uuid4(),
                body,
                name=name,
                attachment_type=AttachmentType.TEXT,
                parent_uuid=parent_uuid,
            )

    def attach_html(self, html: str, name: str) -> None:
        parent_uuid = self._active_parent_uuid()
        if parent_uuid:
            self.lifecycle.attach_data(
                uuid4(),
                html,
                name=name,
                attachment_type=AttachmentType.HTML,
                parent_uuid=parent_uuid,
            )

    def attach_json(self, payload: dict[str, Any] | list[Any], name: str) -> None:
        parent_uuid = self._active_parent_uuid()
        if parent_uuid:
            self.lifecycle.attach_data(
                uuid4(),
                json.dumps(payload, indent=2, default=str),
                name=name,
                attachment_type=AttachmentType.JSON,
                parent_uuid=parent_uuid,
            )

    def finish(self, status: str, message: str = "", error: BaseException | None = None) -> None:
        if not self.test_uuid:
            return
        with self.lifecycle.update_test_case(self.test_uuid) as result:
            result.status = status
            result.stop = now()
            if message or error:
                result.statusDetails = StatusDetails(
                    message=message or str(error),
                    trace=(
                        "".join(traceback.format_exception(type(error), error, error.__traceback__))
                        if error
                        else None
                    ),
                )
        self.lifecycle.write_test_case(self.test_uuid)
        self._step_stack.clear()
        self.test_uuid = None
