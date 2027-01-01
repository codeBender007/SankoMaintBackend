import os
import sys
from pathlib import Path
from sqlalchemy import create_engine, text

BACKEND_ROOT = Path(__file__).resolve().parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

SQL_FILE = BACKEND_ROOT / "Scripts" / "011_seed_moulds_pm_daily_templates.sql"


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
        raise FileNotFoundError(f"SQL seed file not found: {SQL_FILE}")

    batches = _split_sql_batches(SQL_FILE.read_text(encoding="utf-8"))
    engine = create_engine(get_database_url(), future=True)

    with engine.begin() as conn:
        for idx, batch in enumerate(batches, start=1):
            conn.execute(text(batch))
            print(f"[OK] Batch {idx}/{len(batches)} executed.")

        rows = conn.execute(
            text(
                "SELECT frequency, COUNT(*) AS cnt "
                "FROM dbo.moulds_pm_checksheet_templates "
                "WHERE is_active = 1 "
                "GROUP BY frequency;"
            )
        ).fetchall()
        counts = {"Daily": 0, "Quarterly": 0, "Yearly": 0}
        for freq, cnt in rows:
            counts[str(freq)] = int(cnt)

        print(
            f"moulds_pm_checksheet_templates active counts -> "
            f"Daily: {counts['Daily']}, "
            f"Quarterly: {counts['Quarterly']}, "
            f"Yearly: {counts['Yearly']}"
        )

        if counts["Daily"] != 16:
            raise RuntimeError(
                f"Expected exactly 16 Daily templates, found {counts['Daily']}."
            )
        if counts["Quarterly"] != 0 or counts["Yearly"] != 0:
            raise RuntimeError(
                f"Expected 0 Quarterly and 0 Yearly templates, found "
                f"Quarterly={counts['Quarterly']}, Yearly={counts['Yearly']}."
            )


if __name__ == "__main__":
    main()
