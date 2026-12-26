"""Oracle connections and a bounded, process-local connection pool."""
import os
from pathlib import Path
from threading import Lock

import oracledb


def _load_backend_env_file():
    path = Path(__file__).with_name(".env")
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name, value = name.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if name:
            os.environ.setdefault(name, value)


_load_backend_env_file()
_client_lib = os.environ.get("ORACLE_CLIENT_LIB")
if _client_lib or os.environ.get("FPADS_ORACLE_THICK") == "1":
    oracledb.init_oracle_client(lib_dir=_client_lib or None)

_pool = None
_pool_lock = Lock()


def get_connection():
    global _pool
    user = os.environ.get("FPADS_DB_USER") or os.environ.get("DB_USER")
    password = os.environ.get("FPADS_DB_PASSWORD") or os.environ.get("DB_PASSWORD")
    dsn = os.environ.get("FPADS_DB_DSN") or os.environ.get("DB_DSN") or "localhost:1521/xe"
    if not user or not password:
        raise RuntimeError("Configure Oracle credentials in backend/.env.")
    if os.environ.get("FPADS_DB_POOL", "1") == "0":
        return oracledb.connect(user=user, password=password, dsn=dsn)
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                maximum = max(1, min(64, int(os.environ.get("FPADS_DB_POOL_MAX", "8"))))
                _pool = oracledb.create_pool(
                    user=user, password=password, dsn=dsn, min=1, max=maximum,
                    increment=1, getmode=oracledb.POOL_GETMODE_TIMEDWAIT, wait_timeout=5000
                )
    return _pool.acquire()
