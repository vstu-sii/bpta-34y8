import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row


def connect():
    return psycopg.connect(
        os.getenv("DATABASE_URL", ""), row_factory=dict_row, connect_timeout=4
    )


def migrate():
    with connect() as db:
        db.execute("select pg_advisory_xact_lock(3408)")
        db.execute(
            "create table if not exists schema_version(version text primary key)"
        )
        if not db.execute("select to_regclass('student') as t").fetchone()["t"]:
            sql = Path("database/schema.sql").read_text("utf8")
            db.execute(sql.split("BEGIN;", 1)[1].rsplit("COMMIT;", 1)[0])
        for path in sorted(Path("migrations").glob("*.sql")):
            if db.execute(
                "insert into schema_version values (%s) on conflict do nothing returning version",
                (path.name,),
            ).fetchone():
                db.execute(path.read_text("utf8"))
                if path.name != "002_delivery.sql":
                    continue
                from backend.materials import normalize

                for card in db.execute("select id,question from card"):
                    db.execute(
                        "update card set normalized=%s where id=%s",
                        (normalize(card["question"]), card["id"]),
                    )


if __name__ == "__main__":
    migrate()
