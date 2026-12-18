"""Simple MySQL connection and query helpers for PitchPulse (raw SQL, no ORM)."""

import mysql.connector

try:
    import config
except ImportError as error:
    raise ImportError(
        "Missing config.py. Copy config.example.py to config.py and enter your MySQL credentials."
    ) from error

# Active database name used by get_db_connection().
# Automated tests switch this to config.TEST_DB_NAME so the main database is never touched.
ACTIVE_DB_NAME = config.DB_NAME


def set_database_name(database_name):
    """Set which MySQL database name connections should use."""
    global ACTIVE_DB_NAME
    ACTIVE_DB_NAME = database_name


def get_db_connection(database_name=None):
    """Create and return a new MySQL connection."""
    target_db = database_name if database_name is not None else ACTIVE_DB_NAME
    return mysql.connector.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        user=config.DB_USER,
        password=config.DB_PASSWORD,
        database=target_db,
        autocommit=False,
    )


def fetch_one(query, params=()):
    """Execute a read-only SELECT query and return one dictionary row (or None)."""
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(query, params)
        return cursor.fetchone()
    finally:
        cursor.close()
        connection.close()


def fetch_all(query, params=()):
    """Execute a read-only SELECT query and return a list of dictionary rows."""
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(query, params)
        return cursor.fetchall()
    finally:
        cursor.close()
        connection.close()


def execute_write(query, params=()):
    """Execute a single INSERT, UPDATE, or DELETE statement and commit it.

    Returns cursor.rowcount. Rolls back and re-raises on any MySQL error.
    """
    connection = get_db_connection()
    cursor = connection.cursor()
    try:
        cursor.execute(query, params)
        connection.commit()
        return cursor.rowcount
    except mysql.connector.Error:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()
