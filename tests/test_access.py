"""Access rules: who may read and write which table.

Each test steps down from the connecting role into one of the roles created
by migration 003 and then tries something that role should not be able to do.
"""
from contextlib import contextmanager

import psycopg
import pytest
from psycopg import sql

from scripts.load_weather import INSERT_SQL

TABLES = ("cities", "weather_observations", "schema_migrations")
OBSERVATION = ("2026-06-01T12:00:00+00:00", 21.5, 40.0, 12.0, 1)

DENIED = psycopg.errors.InsufficientPrivilege


@contextmanager
def as_role(conn, role):
    """Run a block as another role. A denied statement rolls back cleanly."""
    with conn.transaction():
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
        yield
        conn.execute("RESET ROLE")


@pytest.fixture
def city_id(tx):
    row = tx.execute(
        "INSERT INTO cities (name, country, latitude, longitude, timezone) "
        "VALUES ('Testville', 'Nowhere', 1.000001, 2.000002, 'UTC') "
        "RETURNING id"
    ).fetchone()
    return row[0]


@pytest.fixture
def observed_city(tx, city_id):
    tx.execute(INSERT_SQL, (city_id, *OBSERVATION))
    return city_id


@pytest.fixture
def outsider(tx):
    """A role with every table privilege but no policy, like Supabase's anon."""
    tx.execute("CREATE ROLE glote_test_outsider NOLOGIN")
    tx.execute("GRANT glote_test_outsider TO CURRENT_USER")
    tx.execute("GRANT USAGE ON SCHEMA public TO glote_test_outsider")
    tx.execute(
        "GRANT ALL ON cities, weather_observations, schema_migrations "
        "TO glote_test_outsider"
    )
    tx.execute(
        "GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO glote_test_outsider"
    )
    return "glote_test_outsider"


def test_row_level_security_is_on_for_every_table(conn):
    rows = conn.execute(
        "SELECT relname, relrowsecurity FROM pg_class "
        "WHERE relnamespace = 'public'::regnamespace AND relname = ANY(%s)",
        (list(TABLES),),
    ).fetchall()
    assert dict(rows) == {table: True for table in TABLES}


def test_reader_can_read_both_tables(tx, observed_city):
    with as_role(tx, "glote_reader"):
        cities = tx.execute(
            "SELECT count(*) FROM cities WHERE id = %s", (observed_city,)
        ).fetchone()[0]
        observations = tx.execute(
            "SELECT count(*) FROM weather_observations WHERE city_id = %s",
            (observed_city,),
        ).fetchone()[0]
    assert (cities, observations) == (1, 1)


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO weather_observations (city_id, observed_at) "
        "VALUES (%(city)s, now())",
        "UPDATE weather_observations SET temperature_c = 99",
        "DELETE FROM weather_observations",
        "INSERT INTO cities (name, country, latitude, longitude, timezone) "
        "VALUES ('X', 'Y', 3, 4, 'UTC')",
        "UPDATE cities SET name = 'changed'",
        "DELETE FROM cities",
        "SELECT * FROM schema_migrations",
    ],
)
def test_reader_cannot_write_or_see_migration_history(
    tx, observed_city, statement
):
    with pytest.raises(DENIED):
        with as_role(tx, "glote_reader"):
            tx.execute(statement, {"city": observed_city})


def test_loader_can_add_an_observation(tx, city_id):
    with as_role(tx, "glote_loader"):
        added = tx.execute(INSERT_SQL, (city_id, *OBSERVATION)).rowcount
    assert added == 1


def test_loading_the_same_observation_twice_stores_it_once(tx, city_id):
    with as_role(tx, "glote_loader"):
        first = tx.execute(INSERT_SQL, (city_id, *OBSERVATION)).rowcount
        second = tx.execute(INSERT_SQL, (city_id, *OBSERVATION)).rowcount
    stored = tx.execute(
        "SELECT count(*) FROM weather_observations WHERE city_id = %s",
        (city_id,),
    ).fetchone()[0]
    assert (first, second, stored) == (1, 0, 1)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE weather_observations SET temperature_c = 99",
        "DELETE FROM weather_observations",
        "INSERT INTO cities (name, country, latitude, longitude, timezone) "
        "VALUES ('X', 'Y', 3, 4, 'UTC')",
        "UPDATE cities SET name = 'changed'",
        "DELETE FROM cities",
        "SELECT * FROM schema_migrations",
    ],
)
def test_loader_cannot_change_history_or_cities(tx, observed_city, statement):
    with pytest.raises(DENIED):
        with as_role(tx, "glote_loader"):
            tx.execute(statement)


def test_role_with_grants_but_no_policy_sees_no_rows(
    tx, observed_city, outsider
):
    with as_role(tx, outsider):
        seen = [
            tx.execute(
                sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(t))
            ).fetchone()[0]
            for t in TABLES
        ]
    assert seen == [0, 0, 0]


def test_role_with_grants_but_no_policy_cannot_insert(
    tx, observed_city, outsider
):
    with pytest.raises(DENIED):
        with as_role(tx, outsider):
            tx.execute(INSERT_SQL, (observed_city, "2026-06-02T12:00:00+00:00",
                                    1, 1, 1, 1))


def test_role_with_grants_but_no_policy_changes_nothing(
    tx, observed_city, outsider
):
    # Under row level security these do not raise. They match zero rows.
    with as_role(tx, outsider):
        updated = tx.execute(
            "UPDATE weather_observations SET temperature_c = 99"
        ).rowcount
        deleted = tx.execute("DELETE FROM weather_observations").rowcount
    remaining = tx.execute(
        "SELECT count(*) FROM weather_observations WHERE city_id = %s",
        (observed_city,),
    ).fetchone()[0]
    assert (updated, deleted, remaining) == (0, 0, 1)
