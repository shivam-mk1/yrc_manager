"""Assertion reports retain failures while removing ephemeral session secrets."""

import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest


def test_failure_report_redacts_bearer_without_hiding_failure():
    hook = runpy.run_path(str(Path(__file__).parents[1] / "conftest.py"))[
        "pytest_runtest_makereport"
    ]
    token = "synthetic_session_token_1234567890"
    report = SimpleNamespace(
        outcome="failed",
        longrepr="Assertion failed; Bearer " + token,
        sections=[("stdout", "Authorization: Bearer " + token)],
    )
    wrapper = hook(None, None)
    next(wrapper)
    with pytest.raises(StopIteration) as completed:
        wrapper.send(report)
    safe = completed.value.value
    assert safe.outcome == "failed" and "Assertion failed" in safe.longrepr
    assert token not in safe.longrepr and token not in str(safe.sections)
    assert "[REDACTED]" in safe.longrepr
