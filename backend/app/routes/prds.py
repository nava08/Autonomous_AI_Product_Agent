"""Read the PRD of a case: current content, requirement history, versions, conflicts and approvals."""
import json

from fastapi import APIRouter, Depends, HTTPException

from app import prd as prd_rules
from app.approvals import conflict_record
from app.auth import require
from app.db import get_conn, to_dicts
from app.routes.cases import load_case

router = APIRouter(prefix="/api/cases", tags=["prds"])


@router.get("/{case_id}/prd")
def get_prd(case_id: int, user: dict = Depends(require("case.read"))):
    with get_conn() as conn:
        load_case(conn, case_id, user)                 # requesters may read the PRD of their own case
        prd = prd_rules.get_prd(conn, case_id)
        if prd is None:
            raise HTTPException(404, "this case has no PRD")
        all_items = prd_rules.items(conn, prd["id"])
        conflict_ids = [i["id"] for i in all_items if i["conflicts_with_id"]]
        return {
            "prd": {k: prd[k] for k in ("id", "status", "current_version", "approved_version", "created_at")},
            "sections": prd_rules.sections_of(prd),
            "requirements": [i for i in all_items if i["status"] in ("proposed", "agreed", "conflicted")],
            "requirement_history": all_items,
            "conflicts": [conflict_record(conn, i) for i in conflict_ids],
            "versions": to_dicts(conn.execute("SELECT version, change_summary, created_by, created_at FROM prd_versions "
                                              "WHERE prd_id = ? ORDER BY version", (prd["id"],)).fetchall()),
            "approvals": to_dicts(conn.execute("SELECT id, status, target_version, decided_by, comment, decided_at "
                                               "FROM approvals WHERE approval_type = 'prd' AND target_id = ? ORDER BY id",
                                               (prd["id"],)).fetchall()),
        }


@router.get("/{case_id}/prd/versions/{version}")
def get_prd_version(case_id: int, version: int, user: dict = Depends(require("case.read"))):
    with get_conn() as conn:
        load_case(conn, case_id, user)
        row = conn.execute("""SELECT v.version, v.content_md, v.change_summary, v.created_by, v.created_at
                              FROM prd_versions v JOIN prds p ON p.id = v.prd_id
                              WHERE p.case_id = ? AND v.version = ?""", (case_id, version)).fetchone()
        if row is None:
            raise HTTPException(404, "version not found")
        return dict(row)
