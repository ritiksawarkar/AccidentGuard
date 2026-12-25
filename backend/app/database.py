from pathlib import Path
import ssl

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

from app.config import settings


database_url = settings.DATABASE_URL
ssl_ca_path = Path(settings.DATABASE_SSL_CA_PATH)

engine_kwargs = {
    "pool_pre_ping": True,
    "pool_recycle": 300,
    "pool_size": 10,
    "max_overflow": 5,
    "pool_timeout": 30,
    "echo": False,
}

if database_url.get_backend_name() == "mysql":
    connect_args = {
        "connect_timeout": 15,
        "read_timeout": 30,
        "write_timeout": 30,
    }

    if database_url.host not in (
        "localhost", "127.0.0.1", "::1"
    ):
        if not ssl_ca_path.is_file():
            raise RuntimeError(
                "Database CA certificate is missing."
            )

        ssl_context = ssl.create_default_context(
            cafile=str(ssl_ca_path)
        )

        ssl_context.check_hostname = True
        ssl_context.verify_mode = ssl.CERT_REQUIRED

        connect_args["ssl"] = ssl_context

    engine_kwargs["connect_args"] = connect_args

engine = create_engine(
    database_url,
    **engine_kwargs
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
