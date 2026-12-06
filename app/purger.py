"""
Purging: permanently deletes records older than the configured retention period.

How it works
------------
For each configured sensor, all records with a `last_updated_ts` older than
`retention_days` are deleted in a single DELETE statement.

The `old_state_id` self-reference on the `states` table is a FK that points each
row at the previous state.  Any row whose `old_state_id` points into the set of
rows being deleted must have that reference cleared to NULL before the DELETE can
proceed (otherwise PostgreSQL raises a ForeignKeyViolation).
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import text, func, and_
from sqlalchemy.orm import Session

from .models import States
from .config import SensorConfig

logger = logging.getLogger(__name__)


class DataPurger:

    def __init__(self, session: Session, dry_run: bool = False):
        self.session = session
        self.dry_run = dry_run

    def purge_old_data(self, metadata_id: int, sensor_config: SensorConfig) -> int:
        """
        Delete all records older than `retention_days`.
        Returns the number of records deleted (or that would be deleted in dry-run).
        """
        cutoff_date = datetime.now() - timedelta(days=sensor_config.retention_days)
        cutoff_ts = cutoff_date.timestamp()

        logger.info(f"Purging {sensor_config.entity_id} (data older than {cutoff_date.date()})")

        if self.dry_run:
            return self._count_purgeable(metadata_id, cutoff_ts)

        self._clear_fk_references(metadata_id, cutoff_ts)
        return self._delete(metadata_id, cutoff_ts)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _count_purgeable(self, metadata_id: int, cutoff_ts: float) -> int:
        """Return the number of records that would be deleted (dry-run only)."""
        return self.session.query(func.count(States.state_id)).filter(
            and_(
                States.metadata_id == metadata_id,
                States.last_updated_ts < cutoff_ts,
            )
        ).scalar()

    def _clear_fk_references(self, metadata_id: int, cutoff_ts: float) -> None:
        """
        Set old_state_id = NULL on any row whose old_state_id points at a row
        we are about to delete.  This is required because of the self-referential
        FK (states_old_state_id_fkey); without this step the DELETE raises a
        ForeignKeyViolation.

        The outer UPDATE is also scoped to metadata_id: old_state_id always chains
        to the previous state of the same entity, so without this filter Postgres
        has to scan the entire states table (every entity, all history) instead of
        just this sensor's rows, since old_state_id itself isn't indexed.
        """
        self.session.execute(
            text("""
                UPDATE states
                SET old_state_id = NULL
                WHERE metadata_id = :metadata_id
                    AND old_state_id IN (
                        SELECT state_id FROM states
                        WHERE metadata_id = :metadata_id
                            AND last_updated_ts < :cutoff_ts
                    )
            """),
            {'metadata_id': metadata_id, 'cutoff_ts': cutoff_ts}
        )

    def _delete(self, metadata_id: int, cutoff_ts: float) -> int:
        """Delete all records older than cutoff_ts and commit. Returns rowcount."""
        result = self.session.execute(
            text("""
                DELETE FROM states
                WHERE metadata_id = :metadata_id
                    AND last_updated_ts < :cutoff_ts
            """),
            {'metadata_id': metadata_id, 'cutoff_ts': cutoff_ts}
        )
        self.session.commit()
        return result.rowcount
