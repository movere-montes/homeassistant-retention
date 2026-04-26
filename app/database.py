"""Database connection management"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session

from .config import DatabaseConfig


class DatabaseManager:
    """Opens and closes the database connection, hands out sessions."""

    def __init__(self, db_config: DatabaseConfig):
        self.engine = create_engine(db_config.url, echo=False, pool_pre_ping=True)
        self.SessionLocal = sessionmaker(bind=self.engine)

    def get_session(self) -> Session:
        return self.SessionLocal()

    def close(self):
        self.engine.dispose()
