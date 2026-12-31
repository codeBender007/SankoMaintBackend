import os
import sys
from pathlib import Path
from sqlalchemy import create_engine, text

BACKEND_ROOT = Path(__file__).resolve().parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

SQL_FILE = BACKEND_ROOT / "Scripts" / "010_create_moulds_pm.sql"

EXPECTED_TABLES = (
    "moulds_pm_schedules",
    "moulds_pm_checksheet_templates",
    "moulds_pm_inspections",
    "moulds_pm_responses",
    "moulds_pm_spare_parts",
)


def _split_sql_batches(sql_text: str) -> list[str]:
    batches: list[str] = []
    current: list[str] = []
    for line in sql_text.replace("\r\n", "\n").splitlines():
        if line.strip().upper() == "GO":
            chunk = "\n".join(current).strip()
            if chunk:
                batches.append(chunk)
            current = []
        else:
            current.append(line)
    tail = "\n".join(current).strip()
    if tail:
        batches.append(tail)
    return batches


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    try:
        from app.core.config import settings  # type: ignore

        for attr in (
            "sqlalchemy_database_url",
            "DATABASE_URL",
            "SQLALCHEMY_DATABASE_URI",
            "SQLSERVER_URL",
        ):
            val = getattr(settings, attr, None)
            if val:
                return val
    except Exception:
        pass
    raise RuntimeError(
        "DATABASE_URL env variable or app.core.config settings not found."
    )


def main() -> None:
    if not SQL_FILE.exists():
        raise FileNotFoundError(f"SQL migration file not found: {SQL_FILE}")

    batches = _split_sql_batches(SQL_FILE.read_text(encoding="utf-8"))
    engine = create_engine(get_database_url(), future=True)

    with engine.begin() as conn:
        for idx, batch in enumerate(batches, start=1):
            conn.execute(text(batch))
            print(f"[OK] Batch {idx}/{len(batches)} executed.")

        tables = conn.execute(
            text(
                "SELECT name FROM sys.tables "
                "WHERE name IN ("
                "'moulds_pm_schedules', "
                "'moulds_pm_checksheet_templates', "
                "'moulds_pm_inspections', "
                "'moulds_pm_responses', "
                "'moulds_pm_spare_parts'"
                ") "
                "ORDER BY name;"
            )
        ).fetchall()
        found = [r[0] for r in tables]
        print("Created/Verified tables:", found)

        missing = [t for t in EXPECTED_TABLES if t not in found]
        if missing:
            raise RuntimeError(f"Missing expected tables: {missing}")

        template_count = conn.execute(
            text("SELECT COUNT(*) FROM dbo.moulds_pm_checksheet_templates;")
        ).scalar()
        print("moulds_pm_checksheet_templates row count:", template_count)

        fks = conn.execute(
            text(
                "SELECT OBJECT_NAME(parent_object_id) AS table_name, "
                "       name AS fk_name, "
                "       delete_referential_action_desc AS on_delete "
                "FROM sys.foreign_keys "
                "WHERE OBJECT_NAME(parent_object_id) IN ("
                "'moulds_pm_schedules', "
                "'moulds_pm_checksheet_templates', "
                "'moulds_pm_inspections', "
                "'moulds_pm_responses', "
                "'moulds_pm_spare_parts'"
                ") "
                "ORDER BY table_name, fk_name;"
            )
        ).fetchall()
        print("Foreign keys:")
        for tbl, fk, on_delete in fks:
            print(f"  - {tbl}: {fk} (ON DELETE {on_delete})")


if __name__ == "__main__":
    main()
