# Backend CI validation

## Successful foundation run

[GitHub Actions run 46131165670](https://github.com/shivam-mk1/yrc_manager/actions/runs/46131165670)
was reported successful by the user: **73 passed, zero skipped** (31 unit, 42
PostgreSQL integration), PostgreSQL 16 migration through 0002, actual Uvicorn
startup, liveness/readiness 200, unauthenticated `/auth/me` 401, Ruff and compilation.
The historical local blocker reports are superseded by that CI evidence.

The current session cannot fetch the run page/API. At Phase 3A start the local
HEAD matched cached origin/main at `ce441824c5c0ee98cc773a3a00d40993feac63a7`.
The run's exact head-SHA comparison remains pending independently accessible metadata.

## Phase 3A gate

The existing `.github/workflows/backend-tests.yml` discovers all tests, so the new
request tests are included without weakening or filtering the suite. The fresh
PostgreSQL 16 service has no persistent volume or production connection. Dependency
installation includes the new Pillow/pypdf requirements from `backend/pyproject.toml`.
The existing migration script follows Alembic head (now 0003), and API readiness
checks the shared supported revision constant. The old test assertion of literal
0002 was updated to that constant. Existing migrations 0001 and 0002 are unchanged.

Integration fixtures now supply real private local storage in a per-test temporary
directory. Deterministic OCR providers exercise success/partial/failure with actual
SQL jobs. CI does not claim to have configured production OCR or S3. Default OCR
is disabled and its explicit failure/manual-entry behavior is tested.

No additional service is required: OCR job durability/leases use PostgreSQL.
The real-engine deployment requires Tesseract 5 + English data and Poppler; it is
explicitly configured and runs separately. No in-memory job runner is used.

The workflow runs fresh migrations, actual HTTP health checks, all unit/integration
cases with `--require-integration`, Ruff and compilation, and saves real logs/JUnit.
Any missing DB configuration or skipped tests fail the required gate.

**There is no Phase 3A CI result yet.** See `phase3a-validation.md`. Flutter and
Phase 3B remain on hold until the new migration and expanded workflow pass.
