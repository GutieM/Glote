import os

import psycopg
import pytest
from dotenv import load_dotenv

load_dotenv()


@pytest.fixture
def conn():
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        yield c


@pytest.fixture
def tx(conn):
    """A connection whose work is always rolled back.

    Tests that write rows or create roles use this, so they leave nothing
    behind even when DATABASE_URL points at a real database.
    """
    try:
        yield conn
    finally:
        conn.rollback()
