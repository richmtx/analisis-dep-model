"""Conexión de SOLO LECTURA a MySQL.

Cada conexión abierta por el engine ejecuta `SET SESSION TRANSACTION READ ONLY`,
así que cualquier INSERT/UPDATE/DELETE fallaría en el servidor. Este proyecto
nunca escribe en la base.
"""
import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL, Engine

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    load_dotenv(PROJECT_ROOT / ".env")
    missing = [k for k in ("DB_HOST", "DB_PORT", "DB_USER", "DB_NAME") if not os.getenv(k)]
    if missing:
        raise RuntimeError(f"Faltan variables en .env: {', '.join(missing)}")
    url = URL.create(
        "mysql+pymysql",
        username=os.environ["DB_USER"],
        password=os.getenv("DB_PASSWORD", ""),
        host=os.environ["DB_HOST"],
        port=int(os.environ["DB_PORT"]),
        database=os.environ["DB_NAME"],
        query={"charset": "utf8mb4"},
    )
    engine = create_engine(url, pool_pre_ping=True)

    @event.listens_for(engine, "connect")
    def _read_only(dbapi_conn, _record):
        with dbapi_conn.cursor() as cur:
            cur.execute("SET SESSION TRANSACTION READ ONLY")

    return engine
