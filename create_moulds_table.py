from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
import pyodbc
from app.core.config import settings

SQL_FILE = Path(__file__).resolve().parent / "Scripts" / "006_create_moulds_table.sql"


def _build_odbc_conn_str() -> str:
    db_url = (
        getattr(settings, "DATABASE_URL", "")
        or getattr(settings, "SQLALCHEMY_DATABASE_URI", "")
        or ""
    )
    if db_url.startswith("mssql+pyodbc://"):
        parsed = urlparse(db_url)
        qs = parse_qs(parsed.query)
        server = parsed.hostname or "localhost"
        if parsed.port:
            server = f"{server},{parsed.port}"
        database = parsed.path.lstrip("/")
        driver = qs.get("driver", ["ODBC Driver 18 for SQL Server"])[0]
        trust = qs.get("TrustServerCertificate", ["yes"])[0]

        if parsed.username:
            user = unquote(parsed.username)
            pwd = unquote(parsed.password or "")
            return (
                f"DRIVER={{{driver}}};SERVER={server};DATABASE={database};"
                f"UID={user};PWD={pwd};TrustServerCertificate={trust};"
            )
        return (
            f"DRIVER={{{driver}}};SERVER={server};DATABASE={database};"
            f"Trusted_Connection=yes;TrustServerCertificate={trust};"
        )

    raise RuntimeError(
        "DATABASE_URL format not auto-parsed. Update _build_odbc_conn_str() with your ODBC connection string."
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


def main() -> None:
    if not SQL_FILE.exists():
        raise FileNotFoundError(f"SQL script not found: {SQL_FILE}")

    sql_text = SQL_FILE.read_text(encoding="utf-8")
    batches = _split_sql_batches(sql_text)

    conn_str = _build_odbc_conn_str()
    with pyodbc.connect(conn_str, autocommit=False) as conn:
        cursor = conn.cursor()
        for batch in batches:
            cursor.execute(batch)
        conn.commit()

        cursor.execute("SELECT OBJECT_ID(N'dbo.moulds', N'U')")
        obj_id = cursor.fetchone()[0]
        print(f"Success! dbo.moulds OBJECT_ID = {obj_id}")


if __name__ == "__main__":
    main()
