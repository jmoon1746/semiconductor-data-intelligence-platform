"""Local-dev DB access for the process package (reads .env; never prints credentials)."""
from __future__ import annotations

from pathlib import Path
from typing import Dict

REPO_ROOT = Path(__file__).resolve().parents[1]
LOCAL_HOSTS = ("localhost", "127.0.0.1")


def load_env() -> Dict[str, str]:
    env = {}
    for line in (REPO_ROOT / ".env").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def pg_connect(readonly: bool = True, host: str = "localhost"):
    if host not in LOCAL_HOSTS:
        raise RuntimeError("process package writes only to the local dev DB")
    import psycopg2
    env = load_env()
    conn = psycopg2.connect(host=host, port=int(env.get("POSTGRES_HOST_PORT", 15432)),
                            dbname=env["POSTGRES_DB"], user=env["POSTGRES_USER"],
                            password=env["POSTGRES_PASSWORD"])
    conn.set_session(readonly=readonly)
    return conn


def ch_client(readonly: bool = True, host: str = "localhost"):
    if host not in LOCAL_HOSTS:
        raise RuntimeError("process package writes only to the local dev DB")
    import clickhouse_connect
    env = load_env()
    settings = {"readonly": 1} if readonly else {}
    return clickhouse_connect.get_client(host=host, port=int(env.get("CLICKHOUSE_HTTP_PORT", 8123)),
                                         username=env["CLICKHOUSE_USER"], password=env["CLICKHOUSE_PASSWORD"],
                                         database=env["CLICKHOUSE_DB"], settings=settings)
