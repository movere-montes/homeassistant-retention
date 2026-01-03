import yaml
import os
from typing import List, Optional
from dataclasses import dataclass
from pathlib import Path

# Optional dotenv support; if unavailable, we still read OS environment
try:
    from dotenv import load_dotenv, find_dotenv
    _DOTENV_AVAILABLE = True
except ImportError:
    _DOTENV_AVAILABLE = False


@dataclass
class DatabaseConfig:
    """Database configuration sourced from environment variables (.env)"""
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
        """
        Load sensors from YAML and database configuration from environment (.env).

        .env resolution order:
        1) Load '/app/.env' (project root inside the container) if present.
        2) If not found, load a '.env' next to the YAML config file.
        3) Else, load the first discoverable '.env' via python-dotenv (if installed).
        4) OS environment variables are always respected and can override values.
        """
        # Try to load .env from project root (/app), then fallback to YAML dir, then discoverable
        if _DOTENV_AVAILABLE:
            # 1) Project root (/app)
            project_root = Path(__file__).resolve().parents[1]
            root_dotenv = project_root / ".env"
            loaded = False
            if root_dotenv.exists():
                load_dotenv(dotenv_path=root_dotenv, override=False)
                loaded = True
            else:
                # 2) Same directory as YAML config
                cfg_path = Path(config_file)
                dotenv_path = cfg_path.parent / ".env"
                if dotenv_path.exists():
                    load_dotenv(dotenv_path=dotenv_path, override=False)
                    loaded = True

            # 3) Discoverable .env (fallback)
            if not loaded:
                found = find_dotenv(usecwd=True)
                if found:
                    load_dotenv(found, override=False)

        # Read YAML (sensors only)
        with open(config_file, 'r') as f:
            data = yaml.safe_load(f) or {}

        # Build database config from environment variables
        self.database = DatabaseConfig(
            host=os.getenv('DB_HOST', 'localhost'),
            port=int(os.getenv('DB_PORT', '5432')),
            database=os.getenv('DB_NAME', 'homeassistant'),
            user=os.getenv('DB_USER', 'homeassistant'),
            password=os.getenv('DB_PASSWORD', '')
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
