"""Investigation tools (all read-only). Each handler only uses the safety layer."""
import json
from typing import Literal

from pydantic import Field, model_validator

from app import config
from app.safety.paths import iter_text_files, read_text_file
from app.safety.runner import run_safe
from app.safety.sql_guard import run_readonly_query
from app.tools.base import Tool, ToolArgs, ToolError

# Read-only tools are usable while gathering too: the agent should look at data, logs, code and config
# BEFORE asking the user for details it could find itself. (attempt_fix stays investigating-only.)
READ_PHASES = frozenset({"gathering", "investigating"})


# --- query_sandbox_db ----------------------------------------------------------
class QueryArgs(ToolArgs):
    sql: str = Field(min_length=1, max_length=2000, description="One read-only SELECT (or WITH ... SELECT) query.")


def query_sandbox_db(args: QueryArgs, ctx=None):
    result = run_readonly_query(args.sql)
    return result, f"{result['row_count']} row(s), columns {result['columns']}" + (" (truncated)" if result["truncated"] else "")


# --- read_file -----------------------------------------------------------------
class ReadFileArgs(ToolArgs):
    path: str = Field(min_length=1, max_length=300, description="Path relative to the sandbox root, e.g. collections_app/dashboard.py")
    start_line: int = Field(default=1, ge=1)
    max_lines: int = Field(default=200, ge=1, le=400)


def read_file(args: ReadFileArgs, ctx=None):
    data = read_text_file(args.path)
    lines = data["content"].splitlines()
    chosen = lines[args.start_line - 1: args.start_line - 1 + args.max_lines]
    # Exact text, NO line-number prefixes: attempt_fix needs old_text copied verbatim from the file.
    result = {"path": data["path"], "total_lines": len(lines), "first_line_number": args.start_line,
              "content": "\n".join(chosen),
              "truncated": data["truncated"] or args.start_line - 1 + args.max_lines < len(lines)}
    return result, f"{data['path']} lines {args.start_line}-{args.start_line + len(chosen) - 1} of {len(lines)}"


# --- search_code ---------------------------------------------------------------
class SearchCodeArgs(ToolArgs):
    term: str = Field(min_length=2, max_length=100, description="Plain text to find (case-insensitive, not a regex).")


MAX_MATCHES = 50


def search_code(args: SearchCodeArgs, ctx=None):
    needle = args.term.lower()
    matches = []
    for rel in iter_text_files("."):
        if rel.startswith("logs/"):
            continue                                   # logs have their own tool
        for no, line in enumerate(read_text_file(rel)["content"].splitlines(), start=1):
            if needle in line.lower():
                matches.append({"path": rel, "line": no, "text": line.strip()[:200]})
                if len(matches) > MAX_MATCHES:
                    break
    truncated = len(matches) > MAX_MATCHES
    matches = matches[:MAX_MATCHES]
    return {"term": args.term, "matches": matches, "truncated": truncated}, f"{len(matches)} match(es) for '{args.term}'"


# --- read_logs -----------------------------------------------------------------
class ReadLogsArgs(ToolArgs):
    pattern: str = Field(min_length=2, max_length=100, description="Plain text to find in log lines (case-insensitive).")
    max_lines: int = Field(default=50, ge=1, le=200)


def read_logs(args: ReadLogsArgs, ctx=None):
    needle = args.pattern.lower()
    hits = []
    for rel in iter_text_files("logs"):
        for line in read_text_file(rel)["content"].splitlines():
            if needle in line.lower():
                hits.append({"file": rel, "line": line})
    total = len(hits)
    hits = hits[-args.max_lines:]                       # most recent lines
    return {"pattern": args.pattern, "total_matches": total, "lines": hits}, f"{total} log line(s) match '{args.pattern}'"


# --- call_sandbox_api ----------------------------------------------------------
class SandboxApiArgs(ToolArgs):
    command: Literal["dashboard", "payments-on", "can-call"]
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="YYYY-MM-DD for dashboard / payments-on")
    time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$", description="HH:MM (IST) for can-call")

    @model_validator(mode="after")
    def check_parameters(self):
        if self.command in ("dashboard", "payments-on") and (self.date is None or self.time is not None):
            raise ValueError(f"'{self.command}' needs 'date' only")
        if self.command == "can-call" and (self.time is None or self.date is not None):
            raise ValueError("'can-call' needs 'time' only")
        return self


def call_sandbox_api(args: SandboxApiArgs, ctx=None):
    cli_args = [args.command] + (["--date", args.date] if args.date else ["--time", args.time])
    run = run_safe("sandbox_cli", cli_args, timeout=config.SANDBOX_COMMAND_TIMEOUT)
    if run.timed_out:
        raise ToolError("sandbox API timed out")
    if run.returncode != 0:
        raise ToolError(f"sandbox API failed: {run.stderr.strip()[-500:]}")
    try:
        data = json.loads(run.stdout)
    except json.JSONDecodeError:
        raise ToolError("sandbox API returned invalid JSON") from None
    return {"command": " ".join(cli_args), "response": data}, f"{' '.join(cli_args)} -> {run.stdout.strip()[:150]}"


TOOLS = [
    Tool("query_sandbox_db", "Run one read-only SQL query on the sandbox Collections database. Check the data "
         "yourself instead of asking users for IDs. Tables: payments(ref, account_id, amount, status "
         "'SUCCESS'|'REVERSED'|'FAILED', created_at ISO-8601 ending 'Z' (UTC) or '+05:30' (IST)); "
         "accounts(id, customer_name, agent_code, outstanding); call_logs(account_id, agent_code, attempted_at, "
         "outcome 'CONNECTED'|'NO_ANSWER'|'BLOCKED_WINDOW').",
         QueryArgs, query_sandbox_db, "sandbox.read", READ_PHASES, "read", evidence=True),
    Tool("read_file", "Read a text file (code, config, docs) from the sandbox repository. Returns the exact text "
         "(no line numbers), so lines can be copied verbatim into attempt_fix.old_text. Useful paths: "
         "collections_app/{dashboard,payments,dialer,cli}.py, config/calling_rules.json, logs/app.log.",
         ReadFileArgs, read_file, "sandbox.read", READ_PHASES, "read", evidence=True),
    Tool("search_code", "Find a plain-text term in the sandbox code, config and tests.",
         SearchCodeArgs, search_code, "sandbox.read", READ_PHASES, "read", evidence=True),
    Tool("read_logs", "Find log lines containing a plain-text pattern in the sandbox logs.",
         ReadLogsArgs, read_logs, "sandbox.read", READ_PHASES, "read", evidence=True),
    Tool("call_sandbox_api", "Call the sandbox application's API (dashboard, payments-on, can-call) and get its JSON response.",
         SandboxApiArgs, call_sandbox_api, "sandbox.read", READ_PHASES, "read", evidence=True),
]
