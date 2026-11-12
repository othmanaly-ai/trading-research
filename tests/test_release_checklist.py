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
    auth = ROOT / "config" / "paper_order_test_authorization.json"
    assert (items["AU2"]["status"] == "VERIFIED") == auth.exists()
    assert items["OP1"]["status"] in ("VERIFIED", "IMPLEMENTED_UNVERIFIED")
    assert items["LV1"]["status"] == "VERIFIED" and items["LV2"]["status"] == "MISSING"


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
