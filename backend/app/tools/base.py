"""What a tool is. Every tool is described once, here-shaped, and nowhere else."""
from dataclasses import dataclass
from typing import Callable

from pydantic import BaseModel, ConfigDict, Field


class ToolArgs(BaseModel):
    """Base for every tool's arguments. Unknown fields are rejected, and every call
    must say WHY it is made (stored in the trace for explainability)."""
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=300, description="One sentence: why you are calling this tool.")


class ToolError(Exception):
    """An expected tool failure; the message is returned to the LLM."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args_model: type[ToolArgs]
    handler: Callable[..., tuple[dict, str]]           # handler(args, ctx) -> (structured result, short summary)
    permission: str                                   # checked with authorize_agent()
    allowed_statuses: frozenset[str]                  # case phases where the tool may be used
    kind: str                                         # 'read' | 'write' | 'end_turn'
    evidence: bool = False                            # successful results can be cited as E<id>

    def schema(self) -> dict:
        """The description sent to the LLM (generated from the same Pydantic model that validates)."""
        return {"name": self.name, "description": self.description,
                "parameters": self.args_model.model_json_schema()}
