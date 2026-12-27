"""Import *before* app modules. No project .env, configured database or live providers."""
import contextlib
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from types import ModuleType

import pymysql
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy.schema import CreateTable
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[1]


@contextlib.contextmanager
def private_mysql(tmp):
    exe = Path(os.environ["ProgramFiles"]) / "MySQL/MySQL Server 8.0/bin/mysqld.exe"
    assert exe.is_file()
    data = tmp / "data"
    assert not data.exists()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    schema = "agtest_" + secrets.token_hex(8)
    password = secrets.token_hex(25)
    base = [str(exe), "--no-defaults", "--basedir=" + str(exe.parents[1]), "--datadir=" + str(data),
            "--skip-log-bin", "--mysqlx=0", "--secure-file-priv=NULL", "--innodb-buffer-pool-size=64M"]
    subprocess.run(base + ["--initialize-insecure"], cwd=tmp, check=True, timeout=70,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    init = tmp / "private.sql"
    init.write_text("ALTER USER 'root'@'localhost' IDENTIFIED BY '" + password + "';\n")
    with init.open("a") as f:
        f.write("CREATE USER 'ag_fixture'@'127.0.0.1' IDENTIFIED BY '"+ password +"';\n")
        f.write("GRANT ALL ON *.* TO 'ag_fixture'@'127.0.0.1';\n")
    proc = subprocess.Popen(base + ["--no-monitor","--bind-address=127.0.0.1", "--port=" + str(port),
        "--init-file=" + init.as_posix(), "--skip-name-resolve"], cwd=tmp,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    handle = None
    try:
        last_error=None
        for _ in range(140):
            if proc.poll() is not None:
                raise RuntimeError("Isolated MySQL exited during startup")
            try:
                handle = pymysql.connect(host="127.0.0.1", port=port, user="ag_fixture", password=password,
                                         connect_timeout=2, autocommit=True)
                break
            except pymysql.MySQLError as exc:
                last_error=exc.args[0]
                time.sleep(0.2)
        if handle is None:
            raise RuntimeError(f"Private instance could not connect, code {last_error}")
        with handle.cursor() as cur:
            cur.execute("SELECT @@datadir, @@port")
            path, listening = cur.fetchone()
            if Path(path).resolve() != data.resolve() or listening != port or proc.poll() is not None:
                raise RuntimeError("Unsafe database identity")
            cur.execute("CREATE DATABASE " + schema + " CHARACTER SET utf8mb4")
        engine = create_engine(URL.create("mysql+pymysql", username="ag_fixture", password=password,
            host="127.0.0.1", port=port, database=schema), pool_size=12, max_overflow=45)
        try:
            with engine.connect() as db:
                if db.scalar(text("SELECT DATABASE()")) != schema:
                    raise RuntimeError("Incorrect schema")
            yield engine
        finally:
            engine.dispose()
            with handle.cursor() as cur:
                cur.execute("SHUTDOWN")
            proc.wait(timeout=30)
    finally:
        if handle:
            handle.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=15)


def isolated_database(engine):
    module = ModuleType("app.database")
    module.Base = declarative_base()
    module.SessionLocal = sessionmaker(bind=engine, autoflush=False)
    def get_db():
        with module.SessionLocal() as db:
            yield db
    module.get_db = get_db
    sys.modules[module.__name__] = module
    import app.models
    return module


def migrate(engine, metadata):
    # Reconstruct the pre-v2 ORM shape in a brand new database, never drop existing objects.
    additions = {"accidents": {"request_digest"}, "emergency_contacts": {"paired_at"},
                 "emergency_call_sessions": {"accepted_at", "last_media_at", "probe_after",
                                             "victim_login", "winner_login", "revision"}}
    with engine.begin() as db:
        for table in metadata.sorted_tables:
            if table.name in ("call_work", "call_revocations", "call_devices", "contact_pairings"):
                continue
            ddl = str(CreateTable(table).compile(engine))
            db.exec_driver_sql("\n".join(line for line in ddl.splitlines() if
                not line.strip() or line.strip().split()[0] not in additions.get(table.name, set())))
            for index in table.indexes:
                index.create(db)
        db.exec_driver_sql("INSERT INTO users(full_name,email,phone_number,password_hash) VALUES ('Legacy','old@example.org','0','x')")
        db.exec_driver_sql("INSERT INTO vehicles(user_id,name,vehicle_number,status) VALUES (1,'Legacy','old','unavailable')")
        db.exec_driver_sql("INSERT INTO accidents(vehicle_id,date_str,time_str,status) VALUES (1,'legacy','legacy','cancelled')")
        db.exec_driver_sql("INSERT INTO emergency_call_sessions(accident_id,victim_user_id,livekit_room_name,status) VALUES (1,1,'legacy','ENDED')")
        sql = (ROOT / "migrations/emergency_calls_v2.sql").read_text()
        for statement in sql.split(";"):
            if statement.strip():
                result = db.exec_driver_sql(statement)
                if result.returns_rows:
                    result.fetchall()
        assert db.exec_driver_sql("SELECT status,accepted_at,connected_at FROM emergency_call_sessions").one() == ("ENDED", None, None)
        print("PASS H-migration legacy record preserved")


@contextlib.contextmanager
def isolated(mysql=False):
    if "app.config" in sys.modules or "app.database" in sys.modules or not sys.flags.isolated:
        raise RuntimeError("Run in a fresh process with -I")
    with tempfile.TemporaryDirectory(prefix="ag-calls-") as path:
        tmp = Path(path)
        cwd = Path.cwd()
        os.chdir(tmp)
        try:
            sys.path.insert(0, str(ROOT))
            for k in list(os.environ):
                if k.startswith(("DB_", "LIVEKIT_", "FIREBASE_", "ORS_", "ROUTING_", "GOOGLE_")):
                    del os.environ[k]
            os.environ.update(SECRET_KEY=secrets.token_hex(32), ALGORITHM="HS256",
                              LIVEKIT_URL="wss://isolated.invalid", LIVEKIT_API_KEY=secrets.token_hex(10),
                              LIVEKIT_API_SECRET=secrets.token_hex(32))
            def guard(event, args):
                if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in ("127.0.0.1", "::1"):
                    raise PermissionError("No external sockets in isolated tests")
            sys.addaudithook(guard)
            with (private_mysql(tmp) if mysql else contextlib.nullcontext(create_engine(
                    "sqlite+pysqlite:///:memory:", poolclass=StaticPool,
                    connect_args={"check_same_thread": False}))) as engine:
                if not mysql and engine.url.database != ":memory:":
                    raise RuntimeError("Unsafe test database")
                module = isolated_database(engine)
                if mysql:
                    migrate(engine, module.Base.metadata)
                else:
                    module.Base.metadata.create_all(engine)
                yield module.SessionLocal
                engine.dispose()
        finally:
            os.chdir(cwd)
