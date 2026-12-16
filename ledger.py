"""Verification ledger helpers: chain verification.

The ledger hash is *computed* in exactly one place, the database function
``skillledger.ledger_entry_hash`` (called by the insert trigger). This module
only *verifies* the chain. ``verify_chain_python`` is a deliberately
independent re-implementation of the canonical form so that a bug in the SQL
function cannot hide itself; ``verify_chain_sql`` calls the SQL verifier.
"""
import hashlib
from dataclasses import asdict, dataclass, field

from sqlalchemy import text

TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.%f"


def entry_hash(previous_hash, internship_id, mentor_id, action, timestamp):
    """Canonical entry hash, mirroring skillledger.ledger_entry_hash."""
    canonical = "|".join([
        previous_hash or "",
        str(internship_id),
        str(mentor_id),
        action,
        timestamp.strftime(TIMESTAMP_FORMAT),
    ])
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class BrokenLink:
    ledger_id: int
    chain_seq: int
    reason: str


@dataclass
class ChainReport:
    is_valid: bool
    entries_checked: int
    head_chain_seq: int | None = None
    head_hash: str | None = None
    broken: list = field(default_factory=list)
    broken_links: int = 0

    @property
    def first_broken(self):
        return self.broken[0] if self.broken else None

    def to_dict(self):
        d = asdict(self)
        d["first_broken"] = asdict(self.first_broken) if self.first_broken else None
        return d


def verify_chain_python(connection, stop_at_first=True, batch_size=5000):
    """Recompute every hash in Python, walking the chain in chain_seq order.

    ``connection`` is a SQLAlchemy Connection. Rows are streamed with a
    server-side cursor, so memory use is constant in the size of the ledger.
    """
    result = connection.execution_options(stream_results=True, yield_per=batch_size).execute(text(
        'SELECT ledger_id, chain_seq, internship_id, mentor_id, action, '
        'hash_value, previous_hash, "timestamp" '
        'FROM skillledger.verification_ledger ORDER BY chain_seq'
    ))
    report = ChainReport(is_valid=True, entries_checked=0)
    prev_seq = None
    prev_hash = None
    for row in result:
        report.entries_checked += 1
        reason = None
        stored_hash = row.hash_value.strip() if row.hash_value else row.hash_value
        stored_prev = row.previous_hash.strip() if row.previous_hash else None
        if prev_seq is None and row.chain_seq != 1:
            reason = "chain does not start at sequence 1 (first entries missing)"
        elif prev_seq is not None and row.chain_seq != prev_seq + 1:
            reason = f"sequence gap after chain_seq {prev_seq} (entry removed)"
        elif stored_prev != prev_hash:
            reason = (f"previous_hash does not match the hash of entry chain_seq "
                      f"{prev_seq if prev_seq is not None else '-'} (that entry or this link was altered)")
        elif stored_hash != entry_hash(stored_prev, row.internship_id, row.mentor_id,
                                       row.action, row.timestamp):
            reason = "stored hash does not match recomputed hash (entry fields altered)"
        if reason:
            report.is_valid = False
            report.broken_links += 1
            report.broken.append(BrokenLink(row.ledger_id, row.chain_seq, reason))
            if stop_at_first:
                result.close()
                break
        prev_seq = row.chain_seq
        prev_hash = stored_hash
        report.head_chain_seq = row.chain_seq
        report.head_hash = stored_hash
    return report


def verify_chain_sql(connection):
    """Run the in-database verifier (skillledger.verify_ledger_chain)."""
    row = connection.execute(text("SELECT * FROM skillledger.verify_ledger_chain()")).one()
    report = ChainReport(
        is_valid=row.is_valid,
        entries_checked=row.entries_checked,
        head_chain_seq=row.head_chain_seq,
        head_hash=row.head_hash,
        broken_links=row.broken_links,
    )
    if not row.is_valid:
        report.broken.append(BrokenLink(row.first_broken_ledger_id,
                                        row.first_broken_chain_seq, row.reason))
    return report
