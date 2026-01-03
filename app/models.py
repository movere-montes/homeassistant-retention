"""SQLAlchemy models voor Home Assistant database"""

from sqlalchemy import Column, Integer, String, DateTime, BigInteger
from sqlalchemy.ext.declarative import declarative_base

Base = declarative_base()


class StatesMeta(Base):
    """Home Assistant states_meta tabel"""
    __tablename__ = 'states_meta'
    
    metadata_id = Column(Integer, primary_key=True)
    entity_id = Column(String(255), unique=True, nullable=False, index=True)


class States(Base):
    """Home Assistant states tabel"""
    __tablename__ = 'states'
    
    state_id = Column(BigInteger, primary_key=True)
    metadata_id = Column(Integer, nullable=False, index=True)
    state = Column(String(255))
    last_updated_ts = Column(DateTime, nullable=False, index=True)
    last_changed_ts = Column(DateTime)
