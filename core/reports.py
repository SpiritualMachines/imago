"""
Plain-text acquisition report generation.

Produces a human-readable report suitable for inclusion in a case file.
All data is pulled from the SQLite database — the report is a snapshot
of the case, evidence, and acquisition log at the time of generation.
"""

from datetime import datetime, timezone
from pathlib import Path

from sqlmodel import select

from core.database import get_session
from core.models import AcquisitionLog, Case, Evidence


def generate_report(evidence_id: int) -> str:
    """
    Generate a plain-text acquisition report for the given evidence item.

    Returns the report as a string. Use write_report() to persist it to disk.
    """
    with get_session() as session:
        evidence = session.get(Evidence, evidence_id)
        if not evidence:
            return "Error: evidence record not found in database."

        case = session.get(Case, evidence.case_id)
        logs = session.exec(
            select(AcquisitionLog)
            .where(AcquisitionLog.evidence_id == evidence_id)
            .order_by(AcquisitionLog.timestamp)
        ).all()

    sep = "=" * 72
    lines = [
        "IMAGO DIGITAL FORENSIC ACQUISITION REPORT",
        sep,
        f"Generated:     {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}",
        "",
        "CASE DETAILS",
        "-" * 40,
        f"Case Number:   {case.case_number if case else 'Unknown'}",
        f"Examiner:      {case.examiner if case else 'Unknown'}",
        f"Description:   {case.description if case else ''}",
        f"Case Created:  {_fmt_dt(case.created_at) if case else 'Unknown'}",
        "",
        "EVIDENCE DETAILS",
        "-" * 40,
        f"Evidence ID:   {evidence.id}",
        f"Label:         {evidence.label}",
        f"Source Type:   {evidence.source_type}",
        f"Source Path:   {evidence.source_path}",
        f"Destination:   {evidence.destination_path}",
        f"Status:        {evidence.status}",
        "",
        "ACQUISITION TIMESTAMPS",
        "-" * 40,
        f"Started:       {_fmt_dt(evidence.started_at)}",
        f"Completed:     {_fmt_dt(evidence.completed_at)}",
        f"Duration:      {_duration(evidence.started_at, evidence.completed_at)}",
        "",
        "INTEGRITY",
        "-" * 40,
        f"Bytes Copied:  {evidence.bytes_copied if evidence.bytes_copied is not None else 'N/A'}",
        f"MD5:           {evidence.md5_hash or 'N/A'}",
        f"SHA-256:       {evidence.sha256_hash or 'N/A'}",
        "",
        "ACQUISITION LOG",
        "-" * 40,
    ]

    for log in logs:
        ts = log.timestamp.strftime("%H:%M:%S")
        lines.append(f"[{ts}] [{log.level.upper():5s}] {log.message}")

    lines += ["", sep, "END OF REPORT", ""]

    return "\n".join(lines)


def write_report(evidence_id: int, output_path: Path | str) -> Path:
    """Write the acquisition report to a file and return the resolved path."""
    output_path = Path(output_path)
    content = generate_report(evidence_id)
    output_path.write_text(content, encoding="utf-8")
    return output_path


def _fmt_dt(dt: datetime | None) -> str:
    if dt is None:
        return "N/A"
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


def _duration(start: datetime | None, end: datetime | None) -> str:
    if start is None or end is None:
        return "N/A"
    delta = end - start
    total = int(delta.total_seconds())
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
