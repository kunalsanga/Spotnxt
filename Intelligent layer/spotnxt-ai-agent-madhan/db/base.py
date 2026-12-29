# db/base.py
import logging
from sqlalchemy import MetaData
from sqlalchemy.orm import declarative_base

logger = logging.getLogger(__name__)

# Predictable constraint/index names for Alembic
convention = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s__%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
metadata = MetaData(naming_convention=convention)

# Base is defined and exported. It imports NO models.
Base = declarative_base(metadata=metadata)