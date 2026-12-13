import os
from collections.abc import Iterator

os.environ.setdefault(
    "DATABASE_URL",
    os.environ.get(
        "TEST_DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/finance_test"
    ),
)
os.environ.setdefault("ENCRYPTION_KEY", "q0eD3T1fXzR5m3cR9GmS3e1g2iYcV8b7Qm6vZpR2k1E=")
os.environ["COOKIE_SECURE"] = "false"  # the test client talks plain http

import importlib.util  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import get_engine, get_sessionmaker  # noqa: E402
from app.main import app  # noqa: E402

BACKEND_DIR = os.path.dirname(os.path.dirname(__file__))


@pytest.fixture(scope="session", autouse=True)
def migrated_db() -> Iterator[None]:
    """Build the test schema from the real migrations, so they are tested too."""
    with get_engine().begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    cfg = Config(os.path.join(BACKEND_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND_DIR, "migrations"))
    command.upgrade(cfg, "head")
    yield


def _load_seed(filename: str):
    path = os.path.join(BACKEND_DIR, "migrations", "versions", filename)
    spec = importlib.util.spec_from_file_location(filename[:-3], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.seed


seed_ledger = _load_seed("0002_ledger.py")
seed_budget = _load_seed("0004_budget.py")
seed_tax = _load_seed("0005_tax_reliefs.py")
seed_invest = _load_seed("0006_investments_and_currencies.py")


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    yield
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "TRUNCATE app_user, user_session, recovery_code, audit_log,"
                " txn_tag, tag, posting, txn, payee, import_rule, csv_profile, import_batch,"
                " budget_line, budget_setting, goal, tax_relief, tax_relief_map, tax_claim,"
                " inv_txn, security_price, security, fx_rate,"
                " reconciliation, app_setting, schedule, loan_rate_change, loan, attachment,"
                " notification, push_subscription, commute_trip,"
                " account RESTART IDENTITY CASCADE"
            )
        )
        seed_ledger(conn)
        seed_budget(conn)
        seed_tax(conn)
        seed_invest(conn)


@pytest.fixture
def db() -> Iterator[Session]:
    with get_sessionmaker()() as session:
        yield session


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app, headers={"X-Requested-With": "fetch"}) as c:
        yield c
