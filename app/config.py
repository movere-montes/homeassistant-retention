"""Configuration management"""

import yaml
from typing import List, Optional
from dataclasses import dataclass


@dataclass
class DatabaseConfig:
    """Database configuration"""
    host: str
    port: int
    database: str
    user: str
    password: str
    
    @property
    def url(self) -> str:
        """Generate SQLAlchemy database URL"""
        return (
            f"postgresql://{self.user}:{self.password}"
            f"@{self.host}:{self.port}/{self.database}"
        )


@dataclass
class SensorConfig:
    """Configuration for an individual sensor"""
    entity_id: str
    downsample_after_days: Optional[int] = None
    downsample_interval_minutes: int = 60
    retention_days: Optional[int] = None
    
    def __post_init__(self):
        """Validate configuration"""
        if self.downsample_after_days is not None and self.downsample_after_days < 0:
            raise ValueError(f"downsample_after_days must be non-negative for {self.entity_id}")
        
        if self.retention_days is not None and self.retention_days < 0:
            raise ValueError(f"retention_days must be non-negative for {self.entity_id}")
        
        if self.downsample_interval_minutes < 1:
            raise ValueError(f"downsample_interval_minutes must be at least 1 for {self.entity_id}")


class Config:
    """Main configuration"""
    
    def __init__(self, config_file: str):
        """Load configuration from YAML file"""
        with open(config_file, 'r') as f:
            data = yaml.safe_load(f)
        
        # Parse database config
        db_data = data.get('database', {})
        self.database = DatabaseConfig(
            host=db_data.get('host', 'localhost'),
            port=db_data.get('port', 5432),
            database=db_data.get('database', 'homeassistant'),
            user=db_data.get('user', 'homeassistant'),
            password=db_data.get('password', '')
        )
        
        # Parse sensor configs
        self.sensors: List[SensorConfig] = []
        for sensor_data in data.get('sensors', []):
            self.sensors.append(SensorConfig(
                entity_id=sensor_data['entity_id'],
                downsample_after_days=sensor_data.get('downsample_after_days'),
                downsample_interval_minutes=sensor_data.get('downsample_interval_minutes', 60),
                retention_days=sensor_data.get('retention_days')
            ))
    
    def get_sensor(self, entity_id: str) -> Optional[SensorConfig]:
        """Get a specific sensor configuration"""
        for sensor in self.sensors:
            if sensor.entity_id == entity_id:
                return sensor
        return None
