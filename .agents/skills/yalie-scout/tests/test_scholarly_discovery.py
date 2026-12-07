import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from core.collectors import discovery_engine as engine_module
from core.collectors.discovery_engine import SCHOLARLY_API_FAMILIES, UniversalDiscoveryEngine

ORCID_ID = "0000-0000-0000-000X"
CASES = [
    ("OpenAlex Authors", "api.openalex.org", "search",
     {"results": [{"id": "https://openalex.org/A1", "display_name": "Alex Example"}]},
     {"results": []}, "https://openalex.org/A1"),
    ("Crossref Works", "api.crossref.org", "query.author",
     {"message": {"items": [{"DOI": "10.1234/Synthetic", "title": ["Synthetic Test"]}]}},
     {"message": {"items": []}}, "https://doi.org/10.1234/synthetic"),
    ("ORCID Public Search", "pub.orcid.org", "q",
     {"expanded-result": [{"orcid-id": ORCID_ID, "credit-name": "Alex Example",
                           "email": ["omit@example.invalid"]}]},
     {"num-found": 0}, "https://orcid.org/" + ORCID_ID),
]


@pytest.mark.parametrize("provider,host,param,hit,empty,result_url", CASES)
@pytest.mark.parametrize("scenario", ["hit", "empty", "timeout", "denied", "bad_json"])
def test_scholarly_connectors(monkeypatch, provider, host, param, hit, empty, result_url, scenario):
    def fetch(url, **kwargs):
        target = urlsplit(url)
        assert target.hostname == host
        assert "Alex Example" in parse_qs(target.query)[param][0]
        assert kwargs["timeout"] == 8
        assert kwargs["headers"]["Accept"] == "application/json"
        assert kwargs["headers"]["User-Agent"].startswith("YalieScout/")
        if scenario == "timeout":
            raise requests.Timeout("test timeout")
        if scenario == "denied":
            return SimpleNamespace(status_code=429)
        body = b"<html>" if scenario == "bad_json" else json.dumps(hit if scenario == "hit" else empty).encode()
        return SimpleNamespace(status_code=200, content=body)

    monkeypatch.setattr(engine_module, "safe_fetch", fetch)
    engine = UniversalDiscoveryEngine()
    rows, status, _ = engine.search_scholarly_endpoint(provider, "Alex Example")
    attempt, = engine.last_search_attempts
    assert attempt["status"] == {
        "hit": "COMPLETED", "empty": "NO_RESULTS", "timeout": "FAILED",
        "denied": "BLOCKED", "bad_json": "FAILED",
    }[scenario]
    if scenario == "hit":
        assert rows[0]["url"] == result_url
        assert rows[0]["metadata"]["attribution"] == "UNRESOLVED"
        assert "omit@example.invalid" not in str(rows)
    else:
        assert not rows
    assert status == ("COMPLETED" if scenario in {"hit", "empty"} else attempt["status"])


@pytest.mark.parametrize("provider", SCHOLARLY_API_FAMILIES)
def test_scholarly_connector_obeys_safe_fetch_refusal(monkeypatch, provider):
    from core.collectors import base

    monkeypatch.setattr(base, "validate_safe_url", lambda url: (False, url, None))
    engine = UniversalDiscoveryEngine()
    assert engine.search_scholarly_endpoint(provider, "Alex Example")[1] == "BLOCKED"
    assert engine.last_search_attempts[0]["http_status"] is None


@pytest.mark.parametrize("local_recall", [True, False])
def test_scholarly_runs_when_web_is_blocked(tmp_path, monkeypatch, local_recall):
    payloads = {host: hit for _, host, _, hit, _, _ in CASES}

    def fetch(url, **kwargs):
        payload = payloads.get(urlsplit(url).hostname)
        return SimpleNamespace(status_code=200, content=json.dumps(payload).encode()) if payload else SimpleNamespace(status_code=403)

    monkeypatch.setattr(engine_module, "safe_fetch", fetch)
    monkeypatch.setattr(engine_module.time, "sleep", lambda _: None)
    engine = UniversalDiscoveryEngine(query_budget=4, local_recall=local_recall)
    rows = engine.run_discovery("Alex Example", [], tmp_path)
    assert len(rows) == 3
    assert all(row["candidate_identity"] is None for row in rows)
    assert all(row["metadata"]["evidence_use"] == "DISCOVERY_ONLY" for row in rows)
    assert engine.query_logs[0]["status"] == "BLOCKED"
    assert {log["backend"] for log in engine.query_logs[1:]} == set(SCHOLARLY_API_FAMILIES)
