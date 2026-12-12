"""Mandatory scenarios S2 and S4 end to end: HTTP API + real agent loop + tools + DB.
Only the model's decisions are scripted (ReplayProvider)."""
from app.llm.replay import ReplayProvider, call, reply
from tests.conftest import auth
from tests.test_approvals import q

R = "scenario"
SECTIONS = {
    "problem_statement": "Agents spend about 4 minutes typing notes after each call, so fewer customers are contacted.",
    "business_impact": "More calls per shift should raise collections; team leads report backlogs.",
    "current_baseline": "About 4 minutes of wrap-up per call (stated by ops); calls per shift unknown.",
    "proposed_solution": "Draft call summaries automatically; agents review and confirm.",
    "affected_users": ["collection agents", "team leads"],
    "alternatives": [
        {"option": "AI-drafted call summaries", "pros": "removes most typing", "cons": "needs review",
         "decision": "chosen"},
        {"option": "Shorter structured wrap-up form (no AI)", "pros": "cheap, fast", "cons": "less detail",
         "decision": "deferred"}],
    "acceptance_criteria": [{"id": "AC1", "given": "a finished call", "when": "the agent opens wrap-up",
                             "then": "a draft summary is shown that the agent can edit and save"}],
    "edge_cases": ["call shorter than 10 seconds", "agent rejects the draft"],
    "existing_capabilities": ["call recordings already exist"],
}
INVENTED = [{"name": "wrap-up time", "baseline": "about 4 minutes", "target": "1 minute",
             "target_source": "stakeholder", "measurement": "median hang-up to next call"}]
HONEST = [{**INVENTED[0], "target": "tbd", "target_source": "tbd"}]
REQS = [{"text": "Generate an editable draft summary after every call", "priority": "must",
         "rationale": "agents retype the same details after each call"}]


def respond(text, kind="question"):
    return call("respond_to_user", {"reason": R, "message": text, "kind": kind})


def test_s2_ambiguous_requirement_to_approved_prd_and_tickets(client, use_provider):
    # Turn 1: understand and challenge before building anything
    use_provider(ReplayProvider([
        reply(call("search_knowledge", {"reason": R, "query": "agent productivity wrap-up"}),
              call("classify", {"reason": R, "category": "feature", "confidence": 0.6,
                                "rationale": "new capability requested; problem not yet defined"})),
        reply(respond("Before choosing AI: what slows agents down today, which agents are affected, and how do you "
                      "measure productivity now? Is there a target?")),
    ]))
    res = client.post("/api/cases", json={"message": "We need AI to improve agent productivity."}, headers=auth("riya"))
    cid = res.json()["case"]["id"]
    assert res.json()["agent"]["status"] == "completed" and "Before choosing AI" in res.json()["agent"]["reply"]
    assert q("SELECT status FROM cases WHERE id = ?", cid)[0]["status"] == "defining_requirements"

    # Turn 2: build the PRD; an invented target is refused, then corrected honestly
    p = use_provider(ReplayProvider([
        reply(call("record_facts", {"reason": R, "facts": [
                  {"key": "wrap_up_time", "value": "about 4 minutes per call", "source": "user"}]}),
              call("update_prd", {"reason": R, "change_summary": "first full draft", "sections":
                                  {**SECTIONS, "success_metrics": INVENTED}, "new_requirements": REQS})),
        reply(call("submit_prd_for_approval", {"reason": R, "summary": "PRD for AI call summaries"})),
        reply(call("update_prd", {"reason": R, "change_summary": "target not stated: mark tbd", "sections":
                                  {"success_metrics": HONEST,
                                   "open_questions": ["What wrap-up time target does ops want?"]}})),
        reply(call("submit_prd_for_approval", {"reason": R, "summary": "PRD for AI call summaries"})),
        reply(respond("I drafted the requirements and sent them to a PM. The target is still open - can you get it?",
                      "update")),
    ]))
    res = client.post(f"/api/cases/{cid}/messages", headers=auth("riya"), json={"content":
                      "Agents spend about 4 minutes typing notes after each call; team leads complain. "
                      "I don't know the exact numbers we want."})
    assert res.json()["agent"]["status"] == "completed"
    refused = [m for m in p.requests[2]["messages"] if m["role"] == "tool"][-1]["content"]
    assert "1 was never said" in refused                                 # the honesty check fed back to the model
    prd = client.get(f"/api/cases/{cid}/prd", headers=auth("arjun")).json()
    assert prd["prd"]["status"] == "in_review" and prd["prd"]["current_version"] == 2
    assert prd["sections"]["success_metrics"][0]["target_source"] == "tbd"
    assert prd["approvals"][0]["target_version"] == 2

    # PM approves -> the agent creates tickets in the follow-up turn
    use_provider(ReplayProvider([
        reply(call("create_tickets", {"reason": R, "tickets": [
            {"title": "Draft summary service", "description": "Generate editable drafts from call transcripts",
             "requirement_refs": ["R1"], "acceptance_criteria_ids": ["AC1"]}]})),
        reply(respond("The PM approved the requirements; engineering has a ticket.", "update")),
    ]))
    approval_id = prd["approvals"][0]["id"]
    res = client.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approve"}, headers=auth("arjun"))
    assert res.status_code == 200 and res.json()["agent"]["status"] == "completed"
    assert q("SELECT status FROM cases WHERE id = ?", cid)[0]["status"] == "in_delivery"
    assert q("SELECT requirement_refs, prd_version FROM tickets WHERE case_id = ?", cid) == \
        [{"requirement_refs": '["R1"]', "prd_version": 2}]


def test_s4_conflicting_stakeholders_via_chat(client, use_provider):
    # Setup: an approved PRD whose R1 (CSV) came from PM-A (arjun)
    use_provider(ReplayProvider([
        reply(call("classify", {"reason": R, "category": "enhancement", "confidence": 0.7,
                                "rationale": "reports exist; a download option is requested"})),
        reply(call("update_prd", {"reason": R, "change_summary": "draft from PM-A input",
                                  "sections": {**SECTIONS, "success_metrics": HONEST,
                                               "open_questions": ["Which report sizes matter?"]},
                                  "new_requirements": [{"text": "Reports downloadable as CSV", "priority": "must",
                                                        "rationale": "finance imports CSV into its tools"}]}),
              call("submit_prd_for_approval", {"reason": R, "summary": "report download PRD"})),
        reply(respond("Submitted for approval.", "update")),
    ]))
    cid = client.post("/api/cases", json={"message": "We need an option to download reports as CSV."},
                      headers=auth("arjun")).json()["case"]["id"]
    approval_id = q("SELECT id FROM approvals WHERE case_id = ? AND approval_type = 'prd'", cid)[0]["id"]
    use_provider(ReplayProvider([reply(respond("Approved. Tickets will follow.", "update"))]))
    client.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approve"}, headers=auth("meera"))

    # PM-B contradicts the agreed requirement in chat
    use_provider(ReplayProvider([
        reply(call("raise_requirement_conflict", {"reason": R, "item_ref": "R1", "new_text": "Reports downloadable "
                                                  "only as PDF", "rationale": "auditors require tamper-evident files"})),
        reply(respond("R1 is already agreed (CSV, requested by Arjun). I recorded your PDF request as a conflict "
                      "for a PM to decide; nothing was changed.", "update")),
    ]))
    res = client.post(f"/api/cases/{cid}/messages", headers=auth("meera"),
                      json={"content": "Reports must be PDF only. Auditors require it."})
    assert "nothing was changed" in res.json()["agent"]["reply"]
    assert q("SELECT text, status FROM requirement_items WHERE status = 'agreed'") == \
        [{"text": "Reports downloadable as CSV", "status": "agreed"}]

    conflict_id = q("SELECT id FROM approvals WHERE approval_type = 'conflict'")[0]["id"]
    assert client.post(f"/api/approvals/{conflict_id}/decide", json={"decision": "accept_new"},
                       headers=auth("meera")).status_code == 403                       # author cannot decide
    use_provider(ReplayProvider([reply(respond("Decision recorded: CSV stays.", "update"))]))
    res = client.post(f"/api/approvals/{conflict_id}/decide", headers=auth("arjun"),
                      json={"decision": "keep_existing", "comment": "finance needs CSV; PDF can be a later add-on"})
    assert res.status_code == 200
    record = client.get(f"/api/cases/{cid}/prd", headers=auth("meera")).json()["conflicts"][0]
    assert record["original"]["rationale"] == "finance imports CSV into its tools"
    assert record["proposed"]["rationale"] == "auditors require tamper-evident files"
    assert record["decision"]["status"] == "rejected" and "finance needs CSV" in record["decision"]["comment"]


def test_live_s2_script_runs_end_to_end_with_a_replay_model(capsys, monkeypatch):
    """The live script itself is exercised here with a scripted model, so it can't break silently."""
    import os
    from app.llm import providers
    from scripts import live_scenario_s2
    monkeypatch.setenv("APP_DB_PATH", os.environ.get("APP_DB_PATH", ""))      # restored after the test
    monkeypatch.setattr(providers, "_override", None)
    script = ReplayProvider([
        reply(call("classify", {"reason": R, "category": "feature", "confidence": 0.6,
                                "rationale": "new capability requested; problem unclear"}),
              respond("What slows agents down today?")),
        reply(call("update_prd", {"reason": R, "change_summary": "first full draft",
                                  "sections": {**SECTIONS, "success_metrics": HONEST,
                                               "open_questions": ["What target?"]}, "new_requirements": REQS}),
              call("submit_prd_for_approval", {"reason": R, "summary": "PRD for AI call summaries"})),
        reply(respond("Submitted for approval.", "update")),
    ])
    assert live_scenario_s2.main(provider=script, turns=live_scenario_s2.USER_TURNS[:2]) == 0
    out = capsys.readouterr().out
    assert "status': 'awaiting_approval'" in out and "checks: all pass" in out and "## Requirements" in out
