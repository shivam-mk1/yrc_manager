import os
import re

import pytest


def pytest_addoption(parser):
    parser.addoption(
        "--require-integration",
        action="store_true",
        default=False,
        help="Fail instead of skipping database integration tests",
    )


def pytest_sessionstart(session):
    session.config._yrc_staging_url = os.environ.get(
        "YRC_TEST_STAGING_DATABASE_URL"
    ) or os.environ.get("YRC_DATABASE_URL")
    if session.config.getoption("--require-integration"):
        if not os.environ.get("YRC_TEST_DATABASE_URL"):
            raise pytest.UsageError("Integration gate requires YRC_TEST_DATABASE_URL")
        if os.environ.get("YRC_ALLOW_TEST_DATABASE") != "1":
            raise pytest.UsageError("Integration gate requires YRC_ALLOW_TEST_DATABASE=1")


def pytest_sessionfinish(session, exitstatus):
    if session.config.getoption("--require-integration"):
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        if reporter and reporter.stats.get("skipped"):
            session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield

    # Pytest assertion rewriting may include authenticated request headers.
    # Preserve failures/tracebacks/counts; only redact ephemeral bearer secrets.
    def redact(value):
        return re.sub(r"(?i)(Bearer\s+)[A-Za-z0-9_\-]{20,}", r"\1[REDACTED]", value)

    if report.longrepr is not None:
        original = str(report.longrepr)
        safe = redact(original)
        if safe != original:
            report.longrepr = safe
    report.sections = [(name, redact(value)) for name, value in report.sections]
    return report
