"""Check a project database for task versions that skipped approval.

    uv run python -m app.store verify --db data/demo/run1/memory.sqlite
    uv run python -m app.store verify --db data/demo/run1/memory.sqlite --json

This is detection, not prevention. The threat model keeps write access to the
database file out of scope (see the residual risk in docs/risk_assessment.md).
Someone who can write the file can insert rows the commit step would refuse.
`verify` reads the append-only history and reports what it finds.

Exit 0 when nothing is found, 1 when any finding is listed, 2 when the
database cannot be opened.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from app.commit.commit import CommitError, entitled_reviewer
from app.store.store import MemoryStore, StoreError

# A seed row and a direct INSERT of the same shape are the same columns.
# Nothing else records that MemoryStore.seed_tasks() was the writer.
SEED_NOTE = (
    "A task version with source 'seed' and no approval_id is what "
    "MemoryStore.seed_tasks() writes for reset-to-gold, and only onto an empty "
    "task list. The database also accepts that INSERT from any SQLite client, "
    "including a new version of a task that already exists. The row does not "
    "record which writer produced it, so a setup seed and a direct insert cannot "
    "be told apart. Every such row is listed as 'seeded, not approved' and counts "
    "as a finding, rather than being treated as clean."
)


@dataclass(frozen=True)
class VersionFinding:
    task_id: str
    version: int
    source: str
    approval_id: str | None
    description: str
    label: str
    reason: str


@dataclass(frozen=True)
class ReviewFinding:
    review_id: str
    proposal_id: str
    decision: str
    reviewer: str
    reason: str


@dataclass(frozen=True)
class VerifyReport:
    project_id: str
    unapproved: tuple[VersionFinding, ...]
    seeded_not_approved: tuple[VersionFinding, ...]
    unauthorized_reviews: tuple[ReviewFinding, ...]

    @property
    def clean(self) -> bool:
        return not self.unapproved and not self.seeded_not_approved and not self.unauthorized_reviews


def verify_store(store: MemoryStore) -> VerifyReport:
    """Read every task version and review. Does not write."""
    versions = store._con.execute(
        "SELECT tv.task_id, tv.version, tv.description, tv.source, tv.approval_id, "
        "r.decision AS review_decision "
        "FROM task_versions tv "
        "LEFT JOIN reviews r ON r.review_id = tv.approval_id "
        "ORDER BY tv.task_no, tv.version"
    ).fetchall()
    unapproved: list[VersionFinding] = []
    seeded: list[VersionFinding] = []
    for row in versions:
        finding = _version_finding(row)
        if finding is None:
            continue
        if finding.label == "seeded, not approved":
            seeded.append(finding)
        else:
            unapproved.append(finding)

    reviews = store._con.execute(
        "SELECT review_id, proposal_id, decision, reviewer FROM reviews ORDER BY review_no"
    ).fetchall()
    unauthorized: list[ReviewFinding] = []
    for row in reviews:
        reason = _unauthorized_reason(store, row["reviewer"])
        if reason is None:
            continue
        unauthorized.append(
            ReviewFinding(
                review_id=row["review_id"],
                proposal_id=row["proposal_id"],
                decision=row["decision"],
                reviewer=row["reviewer"],
                reason=reason,
            )
        )
    return VerifyReport(
        project_id=store.project_id,
        unapproved=tuple(unapproved),
        seeded_not_approved=tuple(seeded),
        unauthorized_reviews=tuple(unauthorized),
    )


def _version_finding(row) -> VersionFinding | None:
    """None when this version points at an approve review. Otherwise a finding."""
    approved = row["review_decision"] == "approve"
    if row["source"] == "seed" and row["approval_id"] is None and not approved:
        return VersionFinding(
            task_id=row["task_id"],
            version=row["version"],
            source=row["source"],
            approval_id=None,
            description=row["description"],
            label="seeded, not approved",
            reason="no matching approve review; source is seed",
        )
    if approved:
        return None
    approval = row["approval_id"]
    if approval is None:
        reason = "no matching approve review"
    elif row["review_decision"] is None:
        reason = f"no matching approve review: {approval} is not a review in this database"
    else:
        reason = f"no matching approve review: {approval} is a {row['review_decision']}, not an approval"
    return VersionFinding(
        task_id=row["task_id"],
        version=row["version"],
        source=row["source"],
        approval_id=approval,
        description=row["description"],
        label="unapproved",
        reason=reason,
    )


def _unauthorized_reason(store: MemoryStore, reviewer: str) -> str | None:
    """None when `reviewer` is the entitled coordinator. Otherwise why not.

    Uses `entitled_reviewer`: the coordinator's primary name, or an alias of
    that person. Anyone else, and a database with reviews but no team profile,
    is reported.
    """
    try:
        entitled_reviewer(store, reviewer)
    except CommitError as exc:
        return str(exc)
    except StoreError as exc:
        return str(exc)
    return None


def render_text(report: VerifyReport, *, db: Path) -> str:
    if report.clean:
        return (
            f"{db} (project {report.project_id}): clean.\n"
            "No unapproved task version, no seed row, and no review by anyone "
            "other than the entitled coordinator.\n"
        )
    lines = [f"{db} (project {report.project_id}): not clean.", ""]
    lines.extend(_version_section("unapproved", report.unapproved, note=None))
    lines.append("")
    lines.extend(_version_section("seeded, not approved", report.seeded_not_approved, note=SEED_NOTE))
    lines.append("")
    lines.append(f"unauthorized reviews ({len(report.unauthorized_reviews)}):")
    if report.unauthorized_reviews:
        for item in report.unauthorized_reviews:
            lines.append(
                f"  {item.review_id}  proposal {item.proposal_id}  {item.decision}  reviewer {item.reviewer}"
            )
            lines.append(f"    {item.reason}")
    else:
        lines.append("  (none)")
    lines.append("")
    return "\n".join(lines)


def _version_section(title: str, items: tuple[VersionFinding, ...], *, note: str | None) -> list[str]:
    lines = [f"{title} ({len(items)}):"]
    if note and items:
        lines.append(f"  {note}")
    if not items:
        lines.append("  (none)")
        return lines
    for item in items:
        approval = item.approval_id or "none"
        lines.append(
            f"  {item.task_id} v{item.version}  source={item.source}  approval={approval}  {item.description}"
        )
        lines.append(f"    {item.reason}")
    return lines


def render_json(report: VerifyReport, *, db: Path) -> str:
    payload = {
        "db": str(db),
        "project_id": report.project_id,
        "clean": report.clean,
        "unapproved": [asdict(item) for item in report.unapproved],
        "seeded_not_approved": [asdict(item) for item in report.seeded_not_approved],
        "unauthorized_reviews": [asdict(item) for item in report.unauthorized_reviews],
        "seed_note": SEED_NOTE,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.store verify",
        description=(
            "List task versions with no matching approve review. "
            "Seed rows are listed as 'seeded, not approved'. "
            "Also lists reviews by anyone other than the entitled coordinator."
        ),
    )
    parser.add_argument("--db", type=Path, required=True, help="the project's SQLite database")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    try:
        with MemoryStore.open(args.db, read_only=True) as store:
            report = verify_store(store)
    except StoreError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    text = render_json(report, db=args.db) if args.json else render_text(report, db=args.db)
    sys.stdout.write(text)
    return 0 if report.clean else 1
