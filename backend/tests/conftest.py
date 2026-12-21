from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app import app
from app.core.config import settings
from app.core.rate_limit import limiter
from app.core.rbac import ensure_rbac_seeded
from app.database import get_db
from app.dbmodel import models  # noqa: F401 - register all tables
from app.dbmodel.base import Base


def _ensure_test_database() -> None:
    test_url = make_url(settings.TEST_DATABASE_URL)
    main_url = make_url(settings.DATABASE_URL)
    if test_url.database == main_url.database:
        raise RuntimeError("TEST_DATABASE_URL must be separate from main DATABASE_URL.")

    db_name = test_url.database
    master_url = test_url.set(database="master")

    master_engine = create_engine(master_url, isolation_level="AUTOCOMMIT")
    try:
        with master_engine.connect() as conn:
            conn.execute(
                text(f"IF DB_ID('{db_name}') IS NULL CREATE DATABASE [{db_name}];")
            )
            conn.execute(
                text(f"ALTER DATABASE [{db_name}] SET READ_COMMITTED_SNAPSHOT ON;")
            )
    finally:
        master_engine.dispose()


_ensure_test_database()
test_engine = create_engine(settings.TEST_DATABASE_URL, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


@pytest.fixture(scope="session", autouse=True)
def setup_test_schema() -> Generator[None, None, None]:
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)
    yield
    test_engine.dispose()


@pytest.fixture(autouse=True)
def isolate_upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "CLOUDINARY_CLOUD_NAME", "")
    monkeypatch.setattr(settings, "CLOUDINARY_API_KEY", "")
    monkeypatch.setattr(settings, "CLOUDINARY_API_SECRET", "")


@pytest.fixture(autouse=True)
def disable_rate_limiter_in_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limiter, "enabled", False)
    limiter.reset()


@pytest.fixture(autouse=True)
def reset_database() -> Generator[None, None, None]:
    yield
    with test_engine.begin() as conn:
        # Break circular / self-referential FKs before deleting rows
        conn.execute(text("UPDATE refresh_tokens SET replaced_by_id = NULL"))
        conn.execute(text("UPDATE quotations SET parent_quotation_id = NULL"))
        conn.execute(text("UPDATE vendor_change_requests SET bank_proof_document_id = NULL"))
        conn.execute(
            text(
                "UPDATE vendors SET verifier_id = NULL, "
                "compliance_recommended_by = NULL, compliance_manager_id = NULL"
            )
        )
        conn.execute(text("UPDATE users SET vendor_id = NULL"))
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())


@pytest.fixture()
def db() -> Generator[Session, None, None]:
    session = TestingSessionLocal()
    ensure_rbac_seeded(session)
    session.commit()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db: Session) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        try:
            yield db
        except Exception:
            db.rollback()
            raise

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
