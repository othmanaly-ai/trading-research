"""Release checklist: every status rests on evidence that exists, categories stay separate, record-based statuses come
from records, and the evidence endpoint serves only the checklist's own files. Read-only; no network."""

import json
import re
from pathlib import Path

from trading.dashboard import release_checklist as R

ROOT = Path(__file__).resolve().parents[1]
DOC = (ROOT / "docs" / "RELEASE_CHECKLIST.md").read_text(encoding="utf-8")


def test_every_evidence_path_exists_and_every_item_is_in_the_document():
    data = R.collect()
    items = [i for c in data["categories"] for i in c["items"]]
    assert {i["status"] for i in items} <= set(R.LABELS)
    for i in items:
        assert i["evidence"] or i["decision"], i["id"]
        for p in i["evidence"]:
            assert (ROOT / p).is_file(), (i["id"], p)
        if i["status"] == "OWNER_DECISION":
            assert i["decision"], i["id"]
        assert re.search(rf"\b{i['id']}\b", DOC), f"{i['id']} missing from docs/RELEASE_CHECKLIST.md"
    for p in R.evidence_paths():
        assert (ROOT / p).is_file(), p


def test_categories_are_separate_and_the_release_is_not_declared():
    data = R.collect()
    assert [c["id"] for c in data["categories"]] == ["operational", "execution", "strategy", "authorization", "live"]
    assert data["release"].startswith("NOT A RELEASE CANDIDATE")
    for c in data["categories"]:
        assert c["verdict"] == ("MET" if all(i["status"] == "VERIFIED" for i in c["items"]) else "NOT MET")
    assert all(c["verdict"] == "NOT MET" for c in data["categories"])          # nothing is a release candidate today


def test_record_based_statuses_follow_the_records():
    items = {i["id"]: i for c in R.collect()["categories"] for i in c["items"]}
    approved = json.loads((ROOT / "config" / "approved_strategies.json").read_text(encoding="utf-8")).get("approved") or []
    assert (items["ST1"]["status"] == "MISSING") == (not approved)
    assert R.collect()["strategy"] == ("NO APPROVED ACTIVE STRATEGY" if not approved else items["ST1"]["scope"])
    assert items["EX10"]["status"] == "OWNER_DECISION" and "UNSET" in items["EX10"]["scope"]      # all policies unset
    assert items["EX11"]["status"] == "OWNER_DECISION"                                             # all limits unset
    # a file that exists is never a verified authorization (the dashboard cannot validate it)
    assert items["AU2"]["status"] == "OWNER_DECISION"
    assert items["OP1"]["status"] in ("VERIFIED", "IMPLEMENTED_UNVERIFIED")
    assert items["LV1"]["status"] == "VERIFIED" and items["LV2"]["status"] == "MISSING"


def test_execution_controls_separate_implemented_offline_paper_and_authorized():
    items = {i["id"]: i for c in R.collect()["categories"] for i in c["items"]}
    for iid in ("EX1", "EX2", "EX5", "EX6", "EX8", "EX12", "EX13", "EX16", "EX17", "EX18", "EX19", "EX20"):
        it = items[iid]
        assert it["status"] == "TESTED_OFFLINE", iid                          # never VERIFIED from offline tests alone
        st = it["stages"]
        assert set(st) == {"implemented", "tested_offline", "tested_against_paper", "authorized"}
        assert st["implemented"].startswith("YES") and st["tested_offline"].startswith("YES")
        assert st["tested_against_paper"].startswith("NO") and st["authorized"].startswith("NO"), iid
        assert any(p.startswith("tests/") for p in it["evidence"])
    assert not any(i["status"] == "VERIFIED" for i in items.values() if i["category"] == "execution")


def test_authorized_is_never_yes_because_a_file_exists(tmp_path, monkeypatch):
    from trading.dashboard import execution_readiness as ER
    fake = tmp_path / "paper_order_test_authorization.json"
    fake.write_text("{}", encoding="utf-8")                               # present but meaningless
    monkeypatch.setattr(ER, "AUTHORIZATION", fake)
    rd = {i["id"]: i for i in ER.collect()["items"]}
    assert rd["authorization"]["status"] == "PRESENT, NOT VALIDATED HERE"
    items = {i["id"]: i for c in R.collect()["categories"] for i in c["items"]}
    assert items["AU2"]["status"] == "OWNER_DECISION" and items["EX16"]["stages"]["authorized"].startswith("NO")


def test_unreadable_records_never_count_as_verified(monkeypatch):
    def broken():
        raise OSError("records unreadable")
    monkeypatch.setattr(R, "_dynamic", broken)
    items = [i for c in R.collect()["categories"] for i in c["items"]]
    assert any(i["id"] == "RECORDS" and i["status"] == "MISSING" for i in items)


def test_evidence_endpoint_serves_only_the_allowlist():
    assert R.read_evidence("docs/RELEASE_CHECKLIST.md")[0] == 200
    for bad in (".env", "../.env", "trading/alpaca_client.py/../../.env", "data/monitoring/monitor.sqlite",
                "C:/Windows/win.ini", "config/paper_order_test_authorization.json"):
        assert R.read_evidence(bad)[0] == 404, bad


def test_checklist_module_stays_read_only_and_isolated():
    src = (ROOT / "trading" / "dashboard" / "release_checklist.py").read_text(encoding="utf-8")
    for bad in ("import requests", "import urllib", "import socket", "alpaca_client import", "write_text", "open(",
                "subprocess", "ORDER_SUBMISSION_ENABLED"):
        assert bad not in src, bad
