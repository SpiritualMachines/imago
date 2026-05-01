"""
Data models for Imago cases, evidence items, acquisition logs, and recovery runs.

SQLModel table definitions that drive both the ORM and the SQLite schema.
Changes to these models must also be registered in core/database.py
using verify_and_add_column() to handle existing databases.
"""

from datetime import datetime
from typing import Optional

from sqlmodel import SQLModel, Field


class Case(SQLModel, table=True):
    """Represents a forensic investigation case containing one or more evidence items."""

    id: Optional[int] = Field(default=None, primary_key=True)
    case_number: str = Field(index=True)
    examiner: str
    description: str
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Evidence(SQLModel, table=True):
    """
    Represents a single acquired item of evidence within a case.

    Tracks the source, destination, acquisition status, and hash values
    for both disk images and directory acquisitions.
    """

    id: Optional[int] = Field(default=None, primary_key=True)
    case_id: int = Field(foreign_key="case.id")
    label: str
    source_path: str
    source_type: str  # "disk" or "directory"
    destination_path: str
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    status: str = Field(
        default="pending"
    )  # pending | running | complete | failed | cancelled
    bytes_total: Optional[int] = None
    bytes_copied: Optional[int] = None
    md5_hash: Optional[str] = None
    sha256_hash: Optional[str] = None
    error_message: Optional[str] = None


class AcquisitionLog(SQLModel, table=True):
    """
    Append-only log of events during an acquisition.

    Backs the live log viewer in the TUI and is included in generated reports.
    """

    id: Optional[int] = Field(default=None, primary_key=True)
    evidence_id: int = Field(foreign_key="evidence.id")
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    level: str  # "info" | "warn" | "error"
    message: str


class Recovery(SQLModel, table=True):
    """
    Represents a file recovery run against an acquired disk image.

    Each Recovery record is linked to the Evidence item whose image was scanned.
    Recovered files are written to output_directory on disk.
    """

    id: Optional[int] = Field(default=None, primary_key=True)
    evidence_id: int = Field(foreign_key="evidence.id")
    tool: str = Field(
        default="photorec"
    )  # "photorec" | "foremost" | "extundelete" | "ntfsundelete"
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    status: str = Field(
        default="pending"
    )  # pending | running | complete | failed | cancelled
    output_directory: str
    file_count: Optional[int] = None
    error_message: Optional[str] = None


class RecoveredFile(SQLModel, table=True):
    """
    A single file from a recovery output, with an optional MD5 hash.

    Populated when the user requests hash verification after recovery completes.
    file_path is stored relative to the recovery record's output_directory so
    it remains valid if the library directory is moved.
    file_type is the foremost subdir name for foremost runs, or the lowercase
    file extension (without dot) for all other tools.
    """

    id: Optional[int] = Field(default=None, primary_key=True)
    recovery_id: int = Field(foreign_key="recovery.id")
    file_path: str
    file_type: str = ""
    file_size: int = 0
    md5_hash: Optional[str] = None
