"""Database operations"""

import logging
from datetime import datetime, timedelta
from typing import Optional, Dict, Tuple
from sqlalchemy import create_engine, text, func, and_
from sqlalchemy.orm import sessionmaker, Session

from .models import Base, StatesMeta, States
from .config import DatabaseConfig, SensorConfig

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manages database connections and operations"""
    
    def __init__(self, db_config: DatabaseConfig):
        """Initialize database connection"""
        self.engine = create_engine(db_config.url, echo=False, pool_pre_ping=True)
        self.SessionLocal = sessionmaker(bind=self.engine)
    
    def get_session(self) -> Session:
        """Create new database session"""
        return self.SessionLocal()
    
    def close(self):
        """Close database connection"""
        self.engine.dispose()


class SensorAnalyzer:
    """Analyzes sensor data"""
    
    def __init__(self, session: Session):
        self.session = session
    
    def get_metadata_id(self, entity_id: str) -> Optional[int]:
        """Get metadata_id for an entity"""
        result = self.session.query(StatesMeta.metadata_id).filter(
            StatesMeta.entity_id == entity_id
        ).first()
        return result[0] if result else None
    
    def get_record_count(self, metadata_id: int,
                        before_ts: Optional[float] = None) -> int:
        """Count records for a sensor"""
        query = self.session.query(func.count(States.state_id)).filter(
            States.metadata_id == metadata_id
        )
        if before_ts is not None:
            query = query.filter(States.last_updated_ts < before_ts)
        return query.scalar()
    
    def get_date_range(self, metadata_id: int) -> Tuple[Optional[float], Optional[float]]:
        """Get oldest and newest record timestamps as Unix epoch floats"""
        result = self.session.query(
            func.min(States.last_updated_ts),
            func.max(States.last_updated_ts)
        ).filter(States.metadata_id == metadata_id).first()
        return result if result else (None, None)
    
    def analyze_sensor(self, sensor_config: SensorConfig) -> Optional[Dict]:
        """Analyze sensor and return statistics"""
        metadata_id = self.get_metadata_id(sensor_config.entity_id)
        if not metadata_id:
            logger.warning(f"Entity {sensor_config.entity_id} not found in database")
            return None
        
        # Total number of records
        total_records = self.get_record_count(metadata_id)
        
        # Records that would be downsampled
        downsample_count = 0
        if sensor_config.downsample_after_days:
            cutoff = datetime.now() - timedelta(days=sensor_config.downsample_after_days)
            downsample_count = self.get_record_count(metadata_id, before_ts=cutoff.timestamp())

        # Records that would be deleted
        purge_count = 0
        if sensor_config.retention_days:
            cutoff = datetime.now() - timedelta(days=sensor_config.retention_days)
            purge_count = self.get_record_count(metadata_id, before_ts=cutoff.timestamp())
        
        # Date range
        oldest, newest = self.get_date_range(metadata_id)
        
        return {
            'entity_id': sensor_config.entity_id,
            'metadata_id': metadata_id,
            'total_records': total_records,
            'downsample_count': downsample_count,
            'purge_count': purge_count,
            'oldest_record': oldest,
            'newest_record': newest,
        }


class DataDownsampler:
    """Downsamples sensor data"""
    
    def __init__(self, session: Session, dry_run: bool = False):
        self.session = session
        self.dry_run = dry_run
    
    def downsample_sensor(self, metadata_id: int, sensor_config: SensorConfig) -> int:
        """
        Downsample old data to a lower resolution.
        Returns: number of deleted records.
        """
        cutoff_date = datetime.now() - timedelta(days=sensor_config.downsample_after_days)
        cutoff_ts = cutoff_date.timestamp()
        interval_hours = sensor_config.downsample_interval_minutes / 60

        logger.info(f"Downsampling {sensor_config.entity_id} (data < {cutoff_date.date()})")

        # last_updated_ts is stored as a Unix epoch float, so we use TO_TIMESTAMP()
        # before passing it to DATE_TRUNC or EXTRACT.
        query = text("""
            SELECT
                DATE_TRUNC('hour', TO_TIMESTAMP(last_updated_ts)) +
                    INTERVAL '1 hour' * FLOOR(EXTRACT(EPOCH FROM
                        TO_TIMESTAMP(last_updated_ts)
                        - DATE_TRUNC('hour', TO_TIMESTAMP(last_updated_ts))
                    ) / 3600 / :interval_hours) AS bucket_start,
                COUNT(*) AS point_count,
                AVG(CAST(state AS DOUBLE PRECISION)) AS avg_state,
                MIN(state_id) AS keep_state_id
            FROM states
            WHERE metadata_id = :metadata_id
                AND last_updated_ts < :cutoff_ts
                AND state NOT IN ('unknown', 'unavailable', 'none')
                AND state ~ '^-?[0-9.]+$'
            GROUP BY bucket_start
            HAVING COUNT(*) > 1
            ORDER BY bucket_start
        """)

        result = self.session.execute(
            query,
            {
                'metadata_id': metadata_id,
                'cutoff_ts': cutoff_ts,
                'interval_hours': interval_hours,
            }
        )

        buckets = result.fetchall()
        total_deleted = 0

        for bucket in buckets:
            bucket_start = bucket[0]   # PostgreSQL timestamp (datetime)
            point_count = bucket[1]
            avg_state = bucket[2]
            keep_state_id = bucket[3]

            bucket_end = bucket_start + timedelta(hours=interval_hours)
            # Convert bucket boundaries to epoch floats for comparison against
            # the double-precision last_updated_ts column.
            bucket_start_ts = bucket_start.timestamp()
            bucket_end_ts = bucket_end.timestamp()
            mid_time_ts = (bucket_start + timedelta(hours=interval_hours / 2)).timestamp()

            if not self.dry_run:
                # Update the representative point to the bucket midpoint average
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

                # Clear old_state_id references to rows we're about to delete,
                # otherwise the self-referential FK (states_old_state_id_fkey) blocks the delete.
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

                # Delete all other points in this bucket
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
                total_deleted += deleted.rowcount
            else:
                total_deleted += point_count - 1

        if not self.dry_run:
            self.session.commit()

        return total_deleted


class DataPurger:
    """Deletes old sensor data"""
    
    def __init__(self, session: Session, dry_run: bool = False):
        self.session = session
        self.dry_run = dry_run
    
    def purge_old_data(self, metadata_id: int, sensor_config: SensorConfig) -> int:
        """
        Delete data older than the retention period
        Returns: number of deleted records
        """
        cutoff_date = datetime.now() - timedelta(days=sensor_config.retention_days)
        cutoff_ts = cutoff_date.timestamp()

        logger.info(f"Purging {sensor_config.entity_id} (data < {cutoff_date.date()})")

        if not self.dry_run:
            # Clear old_state_id references to rows we're about to delete.
            self.session.execute(
                text("""
                    UPDATE states
                    SET old_state_id = NULL
                    WHERE old_state_id IN (
                        SELECT state_id FROM states
                        WHERE metadata_id = :metadata_id
                            AND last_updated_ts < :cutoff_ts
                    )
                """),
                {'metadata_id': metadata_id, 'cutoff_ts': cutoff_ts}
            )
            result = self.session.execute(
                text("""
                    DELETE FROM states
                    WHERE metadata_id = :metadata_id
                        AND last_updated_ts < :cutoff_ts
                """),
                {'metadata_id': metadata_id, 'cutoff_ts': cutoff_ts}
            )
            deleted = result.rowcount
            self.session.commit()
        else:
            # Dry run - count how many we would delete
            deleted = self.session.query(func.count(States.state_id)).filter(
                and_(
                    States.metadata_id == metadata_id,
                    States.last_updated_ts < cutoff_ts
                )
            ).scalar()
        
        return deleted
