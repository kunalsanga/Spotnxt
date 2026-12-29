# services/checkpointer.py
import pickle
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Any, Optional, Sequence

from langgraph.checkpoint.base import BaseCheckpointSaver, Checkpoint, CheckpointTuple

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.asyncio import AsyncSession

from db.session import AsyncSessionLocal, engine # Assuming sync engine is available
from models.checkpoint import Checkpoint as CheckpointModel


class PostgresSaver(BaseCheckpointSaver):
    class Config:
        arbitrary_types_allowed = True

    @asynccontextmanager
    async def _get_session(self) -> AsyncGenerator[AsyncSession, None]:
        async with AsyncSessionLocal() as session:
            yield session

    def _dump(self, obj: Any) -> bytes:
        return pickle.dumps(obj)

    def _load(self,  data: bytes) -> Any: # Parameter name is 'data', used inside the method
        return pickle.loads(data)

    async def aget_tuple(self, config: dict) -> Optional[CheckpointTuple]:
        thread_id = config["configurable"]["thread_id"]
        async with self._get_session() as session:
            stmt = (
                select(CheckpointModel)
                .where(CheckpointModel.thread_id == thread_id)
                .order_by(CheckpointModel.thread_ts.desc())
                .limit(1)
            )
            result = await session.execute(stmt)
            if record := result.scalar_one_or_none():
                return CheckpointTuple(
                    config=config,
                    checkpoint=self._load(record.checkpoint),
                    metadata=record.checkpoint_metadata if record.checkpoint_metadata else None, # JSONB column, no _load needed
                    parent_config={
                        "configurable": {
                            "thread_id": thread_id,
                            "thread_ts": record.parent_ts,
                        }
                    } if record.parent_ts else None,
                )
        return None

    async def alist(self, config: dict) -> AsyncGenerator[CheckpointTuple, None]:
        thread_id = config["configurable"]["thread_id"]
        async with self._get_session() as session:
            stmt = (
                select(CheckpointModel)
                .where(CheckpointModel.thread_id == thread_id)
                .order_by(CheckpointModel.thread_ts.desc())
            )
            result = await session.execute(stmt)
            for record in result.scalars():
                yield CheckpointTuple(
                    config={
                        "configurable": {
                            "thread_id": thread_id,
                            "thread_ts": record.thread_ts,
                        }
                    },
                    checkpoint=self._load(record.checkpoint),
                    metadata=record.checkpoint_metadata if record.checkpoint_metadata else None, # JSONB column, no _load needed
                    parent_config={
                        "configurable": {
                            "thread_id": thread_id,
                            "thread_ts": record.parent_ts,
                        }
                    } if record.parent_ts else None,
                )

    async def aput(self, config: dict, checkpoint: Checkpoint, metadata: Optional[dict], task_outputs: Optional[Any] = None) -> dict: # Parameter name is 'metadata', type annotation corrected with ':'
        thread_id = config["configurable"]["thread_id"]
        thread_ts = checkpoint["ts"]
        async with self._get_session() as session:
            session.add(
                CheckpointModel(
                    thread_id=thread_id,
                    thread_ts=thread_ts,
                    parent_ts=checkpoint.get("parent_ts"),
                    checkpoint=self._dump(checkpoint),
                    checkpoint_metadata=metadata if metadata else None, # Uses 'metadata' parameter
                )
            )
            await session.commit()
        return config

    async def aput_writes(
        self, 
        config: dict, 
        task_id: str,
        writes: Sequence[tuple[str, Any]]
    ) -> None:
        """Store intermediate writes to the checkpoint."""
        # Currently a no-op, but implemented to satisfy interface
        pass

    # Implement synchronous methods using synchronous DB operations
    # You need a sync engine/session for these
    SyncSessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    def get_tuple(self, config: dict) -> Optional[CheckpointTuple]:
        thread_id = config["configurable"]["thread_id"]
        with self.SyncSessionLocal() as session: # Use sync session
            stmt = (
                select(CheckpointModel)
                .where(CheckpointModel.thread_id == thread_id)
                .order_by(CheckpointModel.thread_ts.desc())
                .limit(1)
            )
            result = session.execute(stmt) # Use sync execute
            if record := result.scalar_one_or_none(): # Use sync scalar_one_or_none
                return CheckpointTuple(
                    config=config,
                    checkpoint=self._load(record.checkpoint),
                    metadata=record.checkpoint_metadata if record.checkpoint_metadata else None,
                    parent_config={
                        "configurable": {
                            "thread_id": thread_id,
                            "thread_ts": record.parent_ts,
                        }
                    } if record.parent_ts else None,
                )
        return None

    def list(self, config: dict):
        thread_id = config["configurable"]["thread_id"]
        with self.SyncSessionLocal() as session: # Use sync session
            stmt = (
                select(CheckpointModel)
                .where(CheckpointModel.thread_id == thread_id)
                .order_by(CheckpointModel.thread_ts.desc())
            )
            result = session.execute(stmt) # Use sync execute
            for record in result.scalars(): # Use sync scalars
                yield CheckpointTuple(
                    config={
                        "configurable": {
                            "thread_id": thread_id,
                            "thread_ts": record.thread_ts,
                        }
                    },
                    checkpoint=self._load(record.checkpoint),
                    metadata=record.checkpoint_metadata if record.checkpoint_metadata else None,
                    parent_config={
                        "configurable": {
                            "thread_id": thread_id,
                            "thread_ts": record.parent_ts,
                        }
                    } if record.parent_ts else None,
                )

    def put(self, config: dict, checkpoint: Checkpoint, metadata: Optional[dict]): # FIXED: Proper syntax metadata: Optional[dict] with ':'
        thread_id = config["configurable"]["thread_id"]
        thread_ts = checkpoint["ts"]
        with self.SyncSessionLocal() as session: # Use sync session
            session.add(
                CheckpointModel(
                    thread_id=thread_id,
                    thread_ts=thread_ts,
                    parent_ts=checkpoint.get("parent_ts"),
                    checkpoint=self._dump(checkpoint),
                    checkpoint_metadata=metadata if metadata else None, # Use 'metadata' parameter name
                )
            )
            session.commit() # Use sync commit
        return config

    def put_writes(self, config: dict, task_id: str, writes: Sequence[tuple[str, Any]]) -> None:
        # Currently a no-op, but implemented to satisfy interface
        pass


checkpointer = PostgresSaver()