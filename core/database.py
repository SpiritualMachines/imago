"""
SQLite engine setup, session factory, and schema migration helpers.

Each Imago library is a directory that contains an imago.db file.
Call set_library() to activate a library before calling get_session().
Switching libraries re-initialises the engine against the new database.
"""

from contextlib import contextmanager
from pathlib import Path

from sqlmodel import SQLModel, Session, create_engine, text

import core.models  # noqa: F401 — imported to register models with SQLModel.metadata


_engine = None
_current_library_path: Path | None = None


def set_library(library_path: Path) -> None:
    """
    Activate a library directory as the current case database.

    Creates the directory and initialises the SQLite database if they do not
    already exist. Safe to call more than once — each call switches the active
    engine to the new path, allowing the user to change libraries at runtime.
    """
    global _engine, _current_library_path

    library_path = library_path.resolve()
    library_path.mkdir(parents=True, exist_ok=True)

    db_path = library_path / "imago.db"
    _engine = create_engine(f"sqlite:///{db_path}", echo=False)
    SQLModel.metadata.create_all(_engine)
    _current_library_path = library_path
    _run_migrations()


def get_current_library() -> Path | None:
    """Return the currently active library path, or None if no library is loaded."""
    return _current_library_path


def _run_migrations() -> None:
    """Apply incremental schema changes that SQLModel cannot handle automatically."""
    # Register any new columns here using verify_and_add_column() as models evolve.
    pass


def verify_and_add_column(table: str, column: str, column_def: str) -> None:
    """
    Add a column to an existing table if it does not already exist.

    Used to handle schema migrations on databases created by earlier versions
    without requiring Alembic or dropping and recreating tables.
    """
    with _engine.connect() as conn:
        result = conn.execute(text(f"PRAGMA table_info({table})"))
        existing_columns = [row[1] for row in result.fetchall()]
        if column not in existing_columns:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {column_def}"))
            conn.commit()


@contextmanager
def get_session():
    """
    Yield a SQLModel session for the active library database.

    Raises RuntimeError if no library has been selected yet.
    """
    if _engine is None:
        raise RuntimeError("No library selected. Select or create a library first.")
    with Session(_engine) as session:
        yield session
