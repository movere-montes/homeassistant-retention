"""Read-only analysis of sensor data — no data is modified here."""

import logging
from datetime import datetime, timedelta
from typing import Optional, Dict, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from .models import StatesMeta, States
from .config import SensorConfig

logger = logging.getLogger(__name__)


class SensorAnalyzer:
    """Queries record counts and date ranges for a sensor, without touching any data."""

    def __init__(self, session: Session):
        self.session = session

    def get_metadata_id(self, entity_id: str) -> Optional[int]:
        """Return the internal metadata_id for an entity, or None if not found."""
        result = self.session.query(StatesMeta.metadata_id).filter(
            StatesMeta.entity_id == entity_id
        ).first()
        return result[0] if result else None

    def get_record_count(self, metadata_id: int, before_ts: Optional[float] = None) -> int:
        """Count records for a sensor, optionally limited to those before a Unix timestamp."""
        query = self.session.query(func.count(States.state_id)).filter(
            States.metadata_id == metadata_id
        )
        if before_ts is not None:
            query = query.filter(States.last_updated_ts < before_ts)
        return query.scalar()

    def get_date_range(self, metadata_id: int) -> Tuple[Optional[float], Optional[float]]:
        """Return (oldest, newest) Unix epoch timestamps for a sensor's records."""
        result = self.session.query(
            func.min(States.last_updated_ts),
            func.max(States.last_updated_ts)
        ).filter(States.metadata_id == metadata_id).first()
        return result if result else (None, None)

    def analyze_sensor(self, sensor_config: SensorConfig) -> Optional[Dict]:
        """
        Return a summary dict for a sensor:
          - total_records: all records currently in the database
          - downsample_count: records that would be collapsed (older than downsample_after_days)
          - purge_count: records that would be deleted (older than retention_days)
          - oldest_record / newest_record: Unix epoch floats

        Returns None if the entity is not found in the database.
        """
        metadata_id = self.get_metadata_id(sensor_config.entity_id)
        if not metadata_id:
            logger.warning(f"Entity {sensor_config.entity_id} not found in database")
            return None

        total_records = self.get_record_count(metadata_id)

        downsample_count = 0
        if sensor_config.downsample_after_days:
            cutoff = datetime.now() - timedelta(days=sensor_config.downsample_after_days)
            downsample_count = self.get_record_count(metadata_id, before_ts=cutoff.timestamp())

        purge_count = 0
        if sensor_config.retention_days:
            cutoff = datetime.now() - timedelta(days=sensor_config.retention_days)
            purge_count = self.get_record_count(metadata_id, before_ts=cutoff.timestamp())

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
