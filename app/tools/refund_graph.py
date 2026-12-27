"""The refund graph is pure. Its bounded checkpoint is committed with the task."""

from base64 import b64decode, b64encode
from typing import TypedDict
from uuid import UUID

from langgraph.checkpoint.base import WRITES_IDX_MAP, BaseCheckpointSaver, CheckpointTuple
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from langsmith import tracing_context

from app.refund_policies import BASELINE_REFUND_RULE, RefundRule


class TaskCheckpoint(BaseCheckpointSaver):
    """Async saver for one task and one graph with no subgraphs or history API.

    The service serializes access with a task row lock. Keeping the snapshot
    inside that transaction lets a draft, decision and checkpoint roll back together.
    """

    def __init__(self, task_id: UUID, snapshot: dict):
        super().__init__()
        self.thread_id = str(task_id)
        self.checkpoints = dict(snapshot.get("checkpoints", {}))
        self.writes = {key: dict(values) for key, values in snapshot.get("writes", {}).items()}

    def config(self, checkpoint_id=None):
        return {"configurable": {
            "thread_id": self.thread_id, "checkpoint_ns": "", "checkpoint_id": checkpoint_id
        }}

    def snapshot(self):
        return {"checkpoints": self.checkpoints, "writes": self.writes}

    def _pack(self, value):
        kind, data = self.serde.dumps_typed(value)
        return [kind, b64encode(data).decode("ascii")]

    def _unpack(self, packed):
        kind, data = packed
        return self.serde.loads_typed((kind, b64decode(data)))

    def _checkpoint_id(self, config):
        scope = config["configurable"]
        if scope["thread_id"] != self.thread_id or scope.get("checkpoint_ns", ""):
            raise ValueError("Checkpoint scope mismatch")
        return scope.get("checkpoint_id")

    async def aget_tuple(self, config):
        checkpoint_id = self._checkpoint_id(config) or max(self.checkpoints, default=None)
        if checkpoint_id is None or checkpoint_id not in self.checkpoints:
            return None
        checkpoint, metadata, parent = self.checkpoints[checkpoint_id]
        writes = self.writes.get(checkpoint_id, {}).values()
        return CheckpointTuple(
            config=self.config(checkpoint_id),
            checkpoint=self._unpack(checkpoint),
            metadata=metadata,
            parent_config=self.config(parent) if parent else None,
            pending_writes=[
                (task, channel, self._unpack(value))
                for task, channel, value, _, _ in sorted(writes, key=lambda w: (w[3], w[0], w[4]))
            ],
        )

    async def aput(self, config, checkpoint, metadata, new_versions):
        parent = self._checkpoint_id(config)
        checkpoint_id = checkpoint["id"]
        self.checkpoints[checkpoint_id] = [self._pack(checkpoint), metadata, parent]
        return self.config(checkpoint_id)

    async def aput_writes(self, config, writes, task_id, task_path=""):
        checkpoint_id = self._checkpoint_id(config)
        saved = self.writes.setdefault(checkpoint_id, {})
        for index, (channel, value) in enumerate(writes):
            slot = WRITES_IDX_MAP.get(channel, index)
            key = f"{task_id}:{slot}"
            if slot < 0 or key not in saved:
                saved[key] = [task_id, channel, self._pack(value), task_path, slot]


class RefundState(TypedDict, total=False):
    amount_paise: int
    automatic_limit_paise: int
    policy_rule: str
    decision: str


def route(state: RefundState) -> str:
    limit = state.get("automatic_limit_paise", BASELINE_REFUND_RULE.automatic_limit_paise)
    return "review" if state["amount_paise"] > limit else "automatic"


def review(state: RefundState) -> RefundState:
    return {"decision": interrupt({"policy_rule": state.get("policy_rule", BASELINE_REFUND_RULE.rule_id)})}


builder = StateGraph(RefundState)
builder.add_node("review", review)
builder.add_node("automatic", lambda state: {"decision": "automatic"})
builder.add_conditional_edges(START, route, {"review": "review", "automatic": "automatic"})
builder.add_edge("review", END)
builder.add_edge("automatic", END)


async def start_refund(task_id: UUID, amount_paise: int, rule: RefundRule = BASELINE_REFUND_RULE):
    saver = TaskCheckpoint(task_id, {})
    with tracing_context(enabled=False):
        result = await builder.compile(checkpointer=saver).ainvoke(
            {"amount_paise": amount_paise, "automatic_limit_paise": rule.automatic_limit_paise,
             "policy_rule": rule.rule_id}, saver.config(), durability="sync"
        )
    return result, saver.snapshot()


async def resume_refund(task_id: UUID, snapshot: dict, decision: str):
    saver = TaskCheckpoint(task_id, snapshot)
    with tracing_context(enabled=False):
        result = await builder.compile(checkpointer=saver).ainvoke(
            Command(resume=decision), saver.config(), durability="sync"
        )
    return result, saver.snapshot()
