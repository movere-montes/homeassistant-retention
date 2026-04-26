"""
Downsampling: collapses many data points in a time bucket into a single averaged point.

How it works
------------
For each configured sensor, records older than `downsample_after_days` are grouped
into fixed-width time buckets (e.g. 1 minute, 5 minutes).  Buckets that contain
more than one point are reduced to a single row:

  - The kept row's `state` is replaced with the average of all values in the bucket.
  - Its `last_updated_ts` is moved to the midpoint of the bucket.
  - All other rows in the bucket are deleted.

Non-numeric states ('unknown', 'unavailable', 'none') are skipped entirely.

The `old_state_id` self-reference on the `states` table is a FK that points each
row at the previous state.  Any row whose `old_state_id` points into the set of
rows being deleted must have that reference cleared to NULL before the DELETE can
proceed (otherwise PostgreSQL raises a ForeignKeyViolation).
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import SensorConfig

logger = logging.getLogger(__name__)


class DataDownsampler:

    def __init__(self, session: Session, dry_run: bool = False):
        self.session = session
        self.dry_run = dry_run

    def downsample_sensor(self, metadata_id: int, sensor_config: SensorConfig) -> int:
        """
        Downsample records older than `downsample_after_days` into time buckets.
        Returns the number of records deleted (or that would be deleted in dry-run).
        """
        cutoff_date = datetime.now() - timedelta(days=sensor_config.downsample_after_days)
        cutoff_ts = cutoff_date.timestamp()
        interval_hours = sensor_config.downsample_interval_minutes / 60

        logger.info(f"Downsampling {sensor_config.entity_id} (data older than {cutoff_date.date()})")

        buckets = self._find_buckets(metadata_id, cutoff_ts, interval_hours)
        logger.info(f"Found {len(buckets)} bucket(s) with more than one data point")

        total_deleted = 0
        for bucket in buckets:
            deleted = self._process_bucket(metadata_id, bucket, interval_hours)
            total_deleted += deleted

        if not self.dry_run:
            self.session.commit()

        return total_deleted

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _find_buckets(self, metadata_id: int, cutoff_ts: float, interval_hours: float) -> list:
        """
        Return all time buckets (older than cutoff_ts) that contain more than one
        numeric data point.  Each row contains:
          bucket_start, point_count, avg_state, keep_state_id
        """
        # last_updated_ts is stored as a Unix epoch float (double precision), so it
        # must be wrapped in TO_TIMESTAMP() before DATE_TRUNC or EXTRACT can be used.
        result = self.session.execute(
            text("""
                SELECT
                    DATE_TRUNC('hour', TO_TIMESTAMP(last_updated_ts)) +
                        INTERVAL '1 hour' * FLOOR(EXTRACT(EPOCH FROM
                            TO_TIMESTAMP(last_updated_ts)
                            - DATE_TRUNC('hour', TO_TIMESTAMP(last_updated_ts))
                        ) / 3600 / :interval_hours) AS bucket_start,
                    COUNT(*)                              AS point_count,
                    AVG(CAST(state AS DOUBLE PRECISION))  AS avg_state,
                    MIN(state_id)                         AS keep_state_id
                FROM states
                WHERE metadata_id = :metadata_id
                    AND last_updated_ts < :cutoff_ts
                    AND state NOT IN ('unknown', 'unavailable', 'none')
                    AND state ~ '^-?[0-9.]+$'
                GROUP BY bucket_start
                HAVING COUNT(*) > 1
                ORDER BY bucket_start
            """),
            {
                'metadata_id': metadata_id,
                'cutoff_ts': cutoff_ts,
                'interval_hours': interval_hours,
            }
        )
        return result.fetchall()

    def _process_bucket(self, metadata_id: int, bucket, interval_hours: float) -> int:
        """
        Collapse one bucket into a single averaged data point.
        Returns the number of records deleted (or that would be deleted).
        """
        bucket_start = bucket[0]    # datetime returned by PostgreSQL
        point_count  = bucket[1]
        avg_state    = bucket[2]
        keep_state_id = bucket[3]

        bucket_end = bucket_start + timedelta(hours=interval_hours)

        # Convert to epoch floats for comparisons against last_updated_ts (double precision)
        bucket_start_ts = bucket_start.timestamp()
        bucket_end_ts   = bucket_end.timestamp()
        mid_time_ts     = (bucket_start + timedelta(hours=interval_hours / 2)).timestamp()

        if self.dry_run:
            return point_count - 1

        # 1. Replace the kept row with the bucket average at the midpoint timestamp
        self.session.execute(
            text("""
                UPDATE states
                SET state = :avg_state,
                    last_updated_ts = :mid_time
                WHERE state_id = :keep_state_id
            """),
            {
                'avg_state': str(round(avg_state, 3)),
                'mid_time': mid_time_ts,
                'keep_state_id': keep_state_id,
            }
        )

        # 2. Clear old_state_id references pointing at the rows we are about to delete.
        #    The states table has a self-referential FK (states_old_state_id_fkey) where
        #    each row can reference the previous state.  Without this step the DELETE below
        #    raises a ForeignKeyViolation.
        self.session.execute(
            text("""
                UPDATE states
                SET old_state_id = NULL
                WHERE old_state_id IN (
                    SELECT state_id FROM states
                    WHERE metadata_id = :metadata_id
                        AND last_updated_ts >= :bucket_start
                        AND last_updated_ts < :bucket_end
                        AND state_id != :keep_state_id
                )
            """),
            {
                'metadata_id': metadata_id,
                'bucket_start': bucket_start_ts,
                'bucket_end': bucket_end_ts,
                'keep_state_id': keep_state_id,
            }
        )

        # 3. Delete all other rows in this bucket
        deleted = self.session.execute(
            text("""
                DELETE FROM states
                WHERE metadata_id = :metadata_id
                    AND last_updated_ts >= :bucket_start
                    AND last_updated_ts < :bucket_end
                    AND state_id != :keep_state_id
            """),
            {
                'metadata_id': metadata_id,
                'bucket_start': bucket_start_ts,
                'bucket_end': bucket_end_ts,
                'keep_state_id': keep_state_id,
            }
        )
        return deleted.rowcount
