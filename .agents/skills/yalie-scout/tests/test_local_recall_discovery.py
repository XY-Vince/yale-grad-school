from core.collectors.discovery_engine import UniversalDiscoveryEngine, name_variants


def test_aliases_and_chinese_pinyin_are_query_variants_only():
    assert "wang lili" in {variant.casefold() for variant in name_variants("Wang Li-Li")}
    assert "王丽丽" in name_variants("Lili Wang", ("王丽丽",))
    assert "wang lili" in name_variants("王丽丽")


def test_yale_clue_prioritizes_campus_channels():
    engine = UniversalDiscoveryEngine(aliases=("王丽丽",), local_recall=True)
    scheduled = engine.generate_query_families("Lili Wang", ["耶鲁"])
    assert {"NAME_VARIANTS", "GREATER_YALE", "OpenAlex Authors", "Crossref Works", "ORCID Public Search",
            "PROFESSIONAL_REGISTRY"} <= {family for family, _ in scheduled[:10]}
    assert any("elischolar.library.yale.edu" in q for _, queries in scheduled for q in queries)
    plain = UniversalDiscoveryEngine().generate_query_families("Lili Wang", ["independent scholar"])
    assert not any(family == "GREATER_YALE" for family, _ in plain)


def test_recall_keeps_querying_and_retains_backend_failures(tmp_path, monkeypatch):
    engine = UniversalDiscoveryEngine(query_budget=8, yale_ecosystem=True, local_recall=True)
    def blocked(query, max_results):
        engine.last_search_attempts = [{"status": "BLOCKED", "http_status": 429}]
        return [], "BLOCKED", "HTTP 429"

    monkeypatch.setattr(engine, "search_web_endpoint", blocked)
    from types import SimpleNamespace
    monkeypatch.setattr("core.collectors.discovery_engine.safe_fetch",
                        lambda *args, **kwargs: SimpleNamespace(status_code=429))
    monkeypatch.setattr("core.collectors.discovery_engine.time.sleep", lambda _: None)
    assert engine.run_discovery("Lili Wang", [], tmp_path) == []
    assert len(engine.query_logs) == 8
    assert any(log["query_family"] == "GREATER_YALE" for log in engine.query_logs)
    web = [log for log in engine.query_logs if log["backend"] == "DiscoveryWebSearch"]
    assert all(log["attempts"][0]["http_status"] == 429 and log["status"] == "BLOCKED" for log in web)


def test_local_recall_keeps_fetches_pending_review(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from scripts.run_recall_profile import run_recall_investigation
    from scripts.verify_investigation_bundle import BundleVerifier

    seed = "https://faculty.synthetic.scout.invalid/profile"

    def response(url, **kwargs):
        body = (b"<h1>Lili Wang</h1><p>Lili Wang is a Fellow at Yale University.</p>"
                if url == seed else b"No results found")
        return SimpleNamespace(status_code=200, content=body, url=url)

    monkeypatch.setattr("core.collectors.discovery_engine.safe_fetch", response)
    monkeypatch.setattr("scripts.run_recall_profile.safe_fetch", response)
    monkeypatch.setattr("scripts.run_recall_profile.time.sleep", lambda _: None)
    out = run_recall_investigation("Lili Wang", "Yale", output_dir=tmp_path / "bundle",
                                   seed_urls=[seed], query_budget=2, local_recall=True)
    assert (out / "verified_claims.jsonl").read_text() == ""
    row = json.loads((out / "source_inventory.jsonl").read_text().splitlines()[0])
    assert row["evidence_status"] == "unverified"
    assert row["evidence_use"] == "PENDING_REVIEW"
    verifier = BundleVerifier(out, mode="scout")
    assert verifier.audit_all(), verifier.errors
