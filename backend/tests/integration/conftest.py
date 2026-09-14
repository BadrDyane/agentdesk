import os

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db.base import Base


TEST_DATABASE_ENV = "AGENTDESK_TEST_DATABASE_URL"


def _require_disposable_postgres_url() -> str:
    raw_url = os.getenv(TEST_DATABASE_ENV)
    if not raw_url:
        pytest.skip(f"{TEST_DATABASE_ENV} is required for PostgreSQL integration tests")

    url = make_url(raw_url)
    database = (url.database or "").lower()
    if not url.drivername.startswith("postgresql+psycopg"):
        pytest.fail("Integration tests require PostgreSQL through psycopg")
    if "test" not in database or database in {"postgres", "agentdesk", "template0", "template1"}:
        pytest.fail(f"Refusing suspicious non-test database name: {url.database!r}")
    if settings.database_url != raw_url:
        pytest.fail("DATABASE_URL must exactly match AGENTDESK_TEST_DATABASE_URL")
    return raw_url


@pytest.fixture(scope="session")
def postgres_url() -> str:
    return _require_disposable_postgres_url()


@pytest.fixture(scope="session")
def alembic_config(postgres_url: str) -> Config:
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", postgres_url)
    return config


@pytest.fixture(scope="session")
def postgres_engine(postgres_url: str, alembic_config: Config):
    engine = create_engine(postgres_url, pool_pre_ping=True)
    with engine.connect() as connection:
        database, version = connection.execute(
            text("SELECT current_database(), current_setting('server_version_num')")
        ).one()
        if database != make_url(postgres_url).database or "test" not in database.lower():
            pytest.fail(f"Connected database is not the guarded test target: {database!r}")
        if int(version) // 10000 != 15:
            pytest.fail(f"Expected PostgreSQL 15, connected to server_version_num={version}")
        existing = set(inspect(connection).get_table_names())
        if existing:
            pytest.fail(f"Disposable database was not empty before migrations: {sorted(existing)}")

    command.upgrade(alembic_config, "head")
    try:
        yield engine
    finally:
        command.downgrade(alembic_config, "base")
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        engine.dispose()


@pytest.fixture(scope="session")
def postgres_session_factory(postgres_engine):
    return sessionmaker(bind=postgres_engine, expire_on_commit=False)


@pytest.fixture(autouse=True)
def clean_postgres_rows(postgres_engine):
    yield
    with postgres_engine.begin() as connection:
        table_names = [table.name for table in reversed(Base.metadata.sorted_tables)]
        quoted = ", ".join(f'"{name}"' for name in table_names)
        connection.execute(text(f"TRUNCATE TABLE {quoted} CASCADE"))
