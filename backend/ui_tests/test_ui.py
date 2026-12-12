"""Browser tests of every major screen against the REAL backend (uvicorn serving the built UI).

Run from backend/ (after `npm run build` in frontend/):   python -m pytest ui_tests -q
The server gets a temporary database + sandbox seeded with the five [Replay demo] scenarios, and NO LLM
(LLM_PROVIDER is set empty, so a developer's .env key is never used): new agent turns show 'failed'.
"""
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

BACKEND = Path(__file__).resolve().parents[1]
DIST = BACKEND.parent / "frontend" / "dist"
CHROME = "/usr/bin/google-chrome"


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server():
    if not DIST.exists():
        pytest.skip("frontend not built (run npm run build in frontend/)")
    tmp = Path(tempfile.mkdtemp(prefix="cr_ui_"))
    env = {k: v for k, v in os.environ.items() if not k.startswith("LLM_")}
    env.update(APP_DB_PATH=str(tmp / "app.db"), SANDBOX_REPO_DIR=str(tmp / "sbx" / "sandbox_repo"),
               SANDBOX_DB_PATH=str(tmp / "sbx" / "sandbox.db"), LLM_PROVIDER="")
    subprocess.run([sys.executable, "-m", "scripts.seed_demo"], cwd=BACKEND, env=env, check=True, capture_output=True)
    port = _free_port()
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)], cwd=BACKEND,
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            urllib.request.urlopen(url + "/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.2)
    yield url
    proc.terminate()
    proc.wait(10)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox"])
        yield b
        b.close()


@pytest.fixture
def page(browser, server):
    context = browser.new_context()
    pg = context.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(server)
    yield pg
    assert errors == [], f"JavaScript errors: {errors}"
    context.close()


def login(page, username):
    page.get_by_test_id(f"login-{username}").click()
    expect(page.get_by_test_id("current-user")).to_contain_text(username.capitalize())


def open_case(page, title_part):
    page.get_by_test_id("nav-cases").click()
    page.get_by_test_id("case-table").get_by_text(title_part).first.click()


# ------------------------------------------------------------------------------------------------------
def test_login_screen_lists_seeded_users_and_banner(page):
    for u in ("riya", "arjun", "meera", "dev", "admin"):
        expect(page.get_by_test_id(f"login-{u}")).to_be_visible()
    login(page, "riya")
    expect(page.get_by_text("LLM not configured")).to_be_visible()


def test_requester_dashboard_shows_only_own_cases_and_no_staff_tabs(page):
    login(page, "riya")
    expect(page.get_by_test_id("overview")).to_be_visible()              # landing page: overview dashboard
    page.get_by_test_id("nav-cases").click()
    table = page.get_by_test_id("case-table")
    expect(table).to_contain_text("collection dashboard")
    expect(table).not_to_contain_text("download reports")              # arjun's case
    expect(page.get_by_test_id("nav-tickets")).to_have_count(0)
    expect(page.get_by_test_id("nav-admin")).to_have_count(0)


def test_case_detail_shows_conversation_and_agent_replies(page):
    login(page, "riya")
    open_case(page, "collection dashboard")
    chat = page.get_by_test_id("chat")
    expect(chat).to_contain_text("Which date and which number look wrong")
    expect(chat).to_contain_text("Root cause: reversed and failed payments")
    expect(page.get_by_test_id("case-status")).to_have_text("awaiting approval")
    expect(page.get_by_test_id("tab-trace")).to_have_count(0)            # requesters don't see the trace


def test_new_case_is_saved_even_without_llm_and_offers_retry(page):
    login(page, "riya")
    page.get_by_test_id("nav-cases").click()
    page.get_by_test_id("new-case-text").fill("Customers are not receiving WhatsApp messages.")
    page.get_by_test_id("new-case-submit").click()
    expect(page.get_by_test_id("case-title")).to_contain_text("WhatsApp")
    expect(page.get_by_test_id("agent-status")).to_have_text("failed")
    expect(page.get_by_test_id("agent-notice")).to_contain_text("Your input is saved")
    expect(page.get_by_test_id("chat")).to_contain_text("Customers are not receiving WhatsApp messages.")
    page.get_by_test_id("retry-agent").click()
    expect(page.get_by_test_id("agent-notice")).to_contain_text("could not run")


def test_prd_viewer_shows_requirements_versions_and_snapshot(page):
    login(page, "arjun")
    open_case(page, "AI to improve agent productivity")
    page.get_by_test_id("tab-prd").click()
    expect(page.get_by_test_id("prd-version")).to_have_text("2")
    expect(page.get_by_test_id("prd-status")).to_have_text("in review")
    expect(page.get_by_test_id("requirements")).to_contain_text("editable draft summary")
    expect(page.get_by_test_id("prd-versions")).to_contain_text("target was never stated")
    page.get_by_test_id("open-version-1").click()
    expect(page.get_by_test_id("version-md")).to_contain_text("1 minute")      # v1 kept the invented target
    page.get_by_test_id("open-version-2").click()
    expect(page.get_by_test_id("version-md")).to_contain_text("tbd")


def test_conflict_review_author_refused_then_pm_decides(page):
    login(page, "meera")
    page.get_by_test_id("nav-inbox").click()
    card = page.get_by_test_id("conflict-card").first
    expect(card).to_contain_text("finance imports CSV")
    expect(card).to_contain_text("auditors require tamper-evident files")
    approval = page.locator("[data-testid^='approval-']").filter(has=page.get_by_test_id("conflict-card")).first
    approval_id = approval.get_attribute("data-testid").split("-")[1]
    page.get_by_test_id(f"decide-{approval_id}-accept_new").click()
    expect(page.get_by_test_id("decision-error")).to_contain_text("author of a proposed change cannot")

    page.get_by_test_id("user-switch").select_option("arjun")
    page.get_by_test_id("nav-inbox").click()
    page.get_by_test_id(f"decide-{approval_id}-keep_existing").click()        # no comment -> refused
    expect(page.get_by_test_id("decision-error")).to_contain_text("needs a comment")
    page.get_by_test_id(f"comment-{approval_id}").fill("finance needs CSV; PDF later")
    page.get_by_test_id(f"decide-{approval_id}-keep_existing").click()
    expect(page.get_by_test_id("decision-result")).to_contain_text("keep existing recorded")
    open_case(page, "download reports")
    page.get_by_test_id("tab-prd").click()
    expect(page.get_by_test_id("conflict-card")).to_contain_text("finance needs CSV; PDF later")


def test_pm_confirms_s3_reclassification(page):
    login(page, "arjun")
    page.get_by_test_id("nav-inbox").click()
    card = page.locator("[data-testid^='approval-']").filter(has_text="reclassification").first
    approval_id = card.get_attribute("data-testid").split("-")[1]
    page.get_by_test_id(f"decide-{approval_id}-approve").click()
    expect(page.get_by_test_id("decision-result")).to_contain_text("approve recorded")
    open_case(page, "call customers after 7 PM")
    expect(page.get_by_test_id("case-category")).to_have_text("config")
    expect(page.get_by_test_id("case-status")).to_have_text("awaiting validation")


def test_pm_cannot_merge_but_engineer_can_then_requester_validates(page):
    login(page, "arjun")
    page.get_by_test_id("nav-inbox").click()
    expect(page.locator("[data-testid^='approval-']")).not_to_have_count(0)                      # PM has approvals...
    expect(page.locator("[data-approval-type='pr']")).to_have_count(0)                           # ...but never PRs

    page.get_by_test_id("user-switch").select_option("dev")
    page.get_by_test_id("nav-inbox").click()
    pr = page.locator("[data-approval-type='pr']").filter(has_text="collection dashboard").first
    approval_id = pr.get_attribute("data-testid").split("-")[1]
    page.get_by_test_id(f"decide-{approval_id}-approve").click()
    expect(page.get_by_test_id("decision-result")).to_contain_text("approve recorded")

    page.get_by_test_id("user-switch").select_option("riya")
    open_case(page, "collection dashboard")
    expect(page.get_by_test_id("case-status")).to_have_text("awaiting validation")
    page.get_by_test_id("confirm-resolved").click()
    expect(page.get_by_test_id("case-status")).to_have_text("closed")
    expect(page.get_by_test_id("reopen-panel")).to_be_visible()
    page.get_by_test_id("reopen-explanation").fill("The total is wrong again for 2026-12-07")
    page.get_by_test_id("reopen").click()
    expect(page.get_by_test_id("case-status")).to_have_text("investigating")


def test_trace_viewer_shows_evidence_and_details(page):
    login(page, "dev")
    open_case(page, "Early-morning payments")
    page.get_by_test_id("tab-trace").click()
    trace = page.get_by_test_id("trace")
    expect(trace).to_contain_text("attempt_fix")
    expect(trace.locator(".pill.evidence").first).to_be_visible()
    trace.get_by_text("attempt 1: failed at test").click()
    expect(page.get_by_test_id("step-detail")).to_contain_text("test_explicit_ist_offset_late_evening")


def test_engineer_updates_ticket_status(page):
    login(page, "dev")
    page.get_by_test_id("nav-tickets").click()
    table = page.get_by_test_id("tickets")
    expect(table).to_contain_text("CSV download for reports")
    ticket_id = table.locator("[data-testid^='ticket-status-']").first.get_attribute("data-testid").split("-")[-1]
    page.get_by_test_id(f"ticket-status-{ticket_id}").select_option("in_progress")
    expect(page.get_by_test_id(f"ticket-status-{ticket_id}")).to_have_value("in_progress")


def test_admin_runs_followups_and_resets_demo(page):
    login(page, "admin")
    page.get_by_test_id("nav-admin").click()
    page.get_by_test_id("followup-hours").fill("30")
    page.get_by_test_id("run-followups").click()
    expect(page.get_by_test_id("followup-report")).to_contain_text("pending_approval")
    page.get_by_test_id("reset-demo").click()
    page.get_by_test_id("reset-demo").click()                               # two-step confirmation
    expect(page.get_by_text("Demo data reset")).to_be_visible()
    page.get_by_test_id("nav-cases").click()
    expect(page.get_by_text("No cases yet.")).to_be_visible()
