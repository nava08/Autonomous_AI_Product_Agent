"""attempt_fix: the only write tool that touches code. All work happens in app/fix_pipeline.py."""
from pydantic import BaseModel, ConfigDict, Field

from app.tools.base import Tool, ToolArgs


class EditSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=300, description="File under collections_app/, e.g. collections_app/dashboard.py")
    old_text: str = Field(min_length=1, max_length=5000, description="Exact existing text; must occur exactly once in the file.")
    new_text: str = Field(max_length=5000, description="Replacement text.")


class AttemptFixArgs(ToolArgs):
    hypothesis: str = Field(min_length=10, max_length=1000, description="Root-cause hypothesis this fix is based on.")
    edits: list[EditSpec] = Field(min_length=1, max_length=5)
    evidence_refs: list[str | int] = Field(min_length=1, max_length=10, description="Evidence ids such as 'E12' supporting the hypothesis.")


def attempt_fix_handler(args: AttemptFixArgs, ctx):
    from app.fix_pipeline import attempt_fix   # imported here to avoid an import cycle with the registry

    result = attempt_fix(ctx.case_id, args.hypothesis, [e.model_dump() for e in args.edits], args.evidence_refs)
    summary = f"attempt {result['attempt_no']}: {result['outcome']}"
    if result["failure_stage"]:
        summary += f" at {result['failure_stage']} (rolled back: {result['rolled_back']})"
    if result["pr_open"]:
        summary += f", PR open on {result['branch']}, approval #{result['approval_id']}"
    return result, summary


TOOLS = [
    Tool("attempt_fix",
         "Apply a code fix on a new branch and run the full sandbox test suite. On success a PR is opened and an "
         "engineer is asked to approve; on failure everything is rolled back. Requires a bug classification, "
         "evidence and a root-cause hypothesis. Only collections_app/*.py can be edited.",
         AttemptFixArgs, attempt_fix_handler, "sandbox.fix", frozenset({"investigating"}), "write", evidence=True),
]
