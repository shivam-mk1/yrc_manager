"""Reproducible foundation validation gate; exits nonzero when prerequisites are missing."""
import argparse
import importlib.metadata
import os
import subprocess
import sys
import tomllib
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight-only", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text())
    try:
        from packaging.requirements import Requirement
    except ImportError:
        print("BLOCKED: install the test dependencies (packaging is missing)")
        return 2
    requirements = project["project"]["dependencies"] + \
        project["project"]["optional-dependencies"]["test"] + \
        project["project"]["optional-dependencies"]["backup"] + \
        project["build-system"]["requires"]
    errors = []
    for value in requirements:
        requirement = Requirement(value)
        try:
            version = importlib.metadata.version(requirement.name)
        except importlib.metadata.PackageNotFoundError:
            errors.append(f"Missing package: {requirement.name}{requirement.specifier}")
            continue
        if version not in requirement.specifier:
            errors.append(f"Unsupported package: {requirement.name} {version}")
    # Extras are not enforced by `pip check`, so check the security/driver imports too.
    for module in ("argon2", "psycopg"):
        try:
            __import__(module)
        except ImportError:
            errors.append(f"Missing required runtime module: {module}")
    if not os.environ.get("YRC_TEST_DATABASE_URL"):
        errors.append("YRC_TEST_DATABASE_URL is not configured")
    if os.environ.get("YRC_ALLOW_TEST_DATABASE") != "1":
        errors.append("Set YRC_ALLOW_TEST_DATABASE=1 for disposable test schemas")
    if errors:
        for error in errors:
            print("BLOCKED: " + error)
        return 2
    if args.preflight_only:
        print("Prerequisites present; database connectivity has not been checked yet")
        return 0
    commands = [
        [sys.executable, "-m", "pip", "check"],
        [sys.executable, "-m", "ruff", "check", "yrc", "tests", "migrations", "scripts"],
        [sys.executable, "-m", "pytest", "tests/unit", "tests/integration",
         "--require-integration", "-ra", "--junitxml=validation-results.xml"],
    ]
    for command in commands:
        result = subprocess.run(command, cwd=root, check=False)
        if result.returncode:
            return result.returncode
    print("Foundation checks passed. Operational modules still require their own validation.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
