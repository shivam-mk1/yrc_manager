"""Optional socket-free SQL diagnostic; does NOT replace Alembic/integration/HTTP gates.

Always initializes a new private temporary PostgreSQL cluster. Never accepts an
existing data directory/database. Logs contain synthetic test data and DDL only.
"""
import argparse
import subprocess
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bin", type=Path, default=Path("/usr/lib/postgresql/16/bin"))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    artifacts = root / "ci-artifacts" / "phase3c-offline"
    artifacts.mkdir(parents=True, exist_ok=True)
    migrations = sorted((root / "migrations/sql").glob("*.sql"))
    fixtures = root / "tests/integration"
    with tempfile.TemporaryDirectory(prefix="yrc-3c-sql-") as directory:
        data = Path(directory) / "data"
        initialized = subprocess.run(
            [str(args.pg_bin / "initdb"), "-D", str(data), "--auth-local=peer",
             "--auth-host=scram-sha-256", "--no-instructions"],
            capture_output=True, text=True, check=False,
        )
        (artifacts / "init.log").write_text(initialized.stdout + initialized.stderr)
        if initialized.returncode:
            raise RuntimeError("Private cluster initialization failed; see init.log")

        def execute(label, sections, sentinel):
            # -j reads one query per blank line. Preserve SQL line/comment boundaries,
            # but keep complete migration/function bodies in the same query.
            sql = "\n\n".join("\n".join(line for line in section.splitlines() if line.strip())
                                for section in sections)
            sql += f"\n\nSELECT '{sentinel}';\n\n"
            result = subprocess.run(
                [str(args.pg_bin / "postgres"), "--single", "-D", str(data), "-j", "postgres"],
                input=sql, capture_output=True, text=True, check=False,
            )
            output = result.stdout + result.stderr
            (artifacts / f"{label}.log").write_text(output)
            if result.returncode or "ERROR:" in output or "FATAL:" in output \
                    or sentinel not in result.stdout:
                raise RuntimeError(f"SQL diagnostic failed: {label}; inspect private logs")
            print(f"{label}: {sentinel}", flush=True)

        execute("ddl", [p.read_text() for p in migrations], "PHASE3C_DDL_OK")
        execute("assertions", [(fixtures / "phase3c_assertions.sql").read_text()],
                "PHASE3C_SQL_ASSERTIONS_OK")
        execute("legacy-upgrade", [
            "CREATE SCHEMA legacy3c; SET search_path=legacy3c;",
            *[p.read_text() for p in migrations if p.name[:4] < "0005"],
            (fixtures / "phase3c_legacy.sql").read_text(),
            "CREATE TABLE original_donations AS "
            "SELECT id,to_jsonb(d) AS original FROM donations d;",
            (root / "migrations/sql/0005_donors_donations.sql").read_text(),
            """
            DO $$ BEGIN
             IF EXISTS(SELECT 1 FROM donations d JOIN original_donations b ON b.id=d.id
                WHERE (to_jsonb(d)-ARRAY['domain_id','idempotency_key','goodies_version'])
                  <>b.original)
             THEN RAISE EXCEPTION 'Legacy fields changed'; END IF;
             IF EXISTS(SELECT 1 FROM donor_profiles
                WHERE domain_id IS NOT NULL OR created_by_user_id IS NOT NULL)
             THEN RAISE EXCEPTION 'Fabricated legacy owner'; END IF;
             IF (SELECT COUNT(*) FROM goodies_events WHERE event_type='LEGACY_SNAPSHOT'
                AND actor_user_id IS NULL)<>2
             THEN RAISE EXCEPTION 'Legacy goodies snapshots missing'; END IF;
             IF EXISTS(SELECT 1 FROM donations WHERE (request_id IS NULL)<>(domain_id IS NULL))
             THEN RAISE EXCEPTION 'Legacy scope derived incorrectly'; END IF;
            END; $$;
            """,
        ], "PHASE3C_LEGACY_UPGRADE_OK")
    print("Limited SQL diagnostics only; required Alembic, pytest and HTTP gates remain separate")
    print(f"Synthetic logs: {artifacts}")


if __name__ == "__main__":
    main()
