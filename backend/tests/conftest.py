import os

import pytest


def pytest_addoption(parser):
    parser.addoption("--require-integration", action="store_true", default=False,
                     help="Fail instead of skipping database integration tests")


def pytest_sessionstart(session):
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
