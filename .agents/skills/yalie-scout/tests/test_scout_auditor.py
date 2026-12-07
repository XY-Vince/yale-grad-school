"""Offline synthetic positive/negative controls for the scout audit boundary."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.verify_investigation_bundle import BundleVerifier


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def seal(root):
    files = {}
    for path in root.rglob("*"):
        if path.is_file() and path.name != "manifest.json":
            data = path.read_bytes()
            files[str(path.relative_to(root))] = {"sha256": hashlib.sha256(data).hexdigest(), "byte_size": len(data)}
    write_json(root / "manifest.json", {"run_outcome": "COMPLETED", "files": files})


def bundle(root, source=None, excerpt=None, suffix=".txt", rendered=None):
    """All source/status/query values are test data; no requests are performed."""
    root.mkdir(parents=True, exist_ok=True)
    excerpt = excerpt or "Alice Wang (王爱丽) is a student at Yale University (耶鲁大学)."
    source = source or excerpt
    raw = root / "raw_sources" / ("profile" + suffix)
    raw.parent.mkdir()
    if isinstance(source, bytes):
        raw.write_bytes(source)
    else:
        raw.write_text(source, encoding="utf-8")
    data = raw.read_bytes()
    src = {"source_id": "SRC-01", "url": "https://synthetic.scout.invalid/profile",
           "http_status": 200, "evidence_status": "usable", "capture_method": "raw_bytes", "local_path": str(raw.relative_to(root)),
           "sha256": hashlib.sha256(data).hexdigest(), "byte_size": len(data)}
    (root / "source_inventory.jsonl").write_text(json.dumps(src) + "\n")
    claim = {"claim_id": "VCLM-01", "candidate_id": "CAND-01", "subject": "Alice Wang",
             "predicate": "affiliated_with", "object": "Yale University", "source_id": "SRC-01",
             "verbatim_excerpt": excerpt}
    (root / "verified_claims.jsonl").write_text(json.dumps(claim, ensure_ascii=False) + "\n")
    write_json(root / "dossier.json", {"primary_candidate_id": "CAND-01", "statements": [{
        "statement_id": "STMT-01", "rendered_text": rendered or excerpt, "backed_claim_ids": ["VCLM-01"]}]})
    (root / "recall_report.md").write_text("## 5. 完整线索与候选实体附表\n" + (rendered or excerpt) + ' [VCLM-01](#vclm-01)\n<a id="vclm-01"></a>\n')
    (root / "query_logs.jsonl").write_text(json.dumps({"query_text": "SYNTHETIC OFFLINE CONTROL",
        "executed_at": "2026-10-17T00:00:00Z", "status": "COMPLETED"}) + "\n")
    seal(root)
    return root


def audit(root, mode="scout"):
    verifier = BundleVerifier(root, mode=mode)
    verifier.audit_all()
    return verifier


def test_chinese_translation_preserved_without_semantic_certification(tmp_path):
    root = bundle(tmp_path / "case", rendered="王爱丽在耶鲁大学就读。")
    v = audit(root)
    assert not v.errors
    assert v.assessment()["result"] == "CHECKED"
    assert v.assessment()["semantic_review"] == "NOT_PERFORMED_REQUIRES_REVIEW"
    assert v.assessment()["open_web_recall"] == "UNKNOWN"
    strict = audit(root, "strict")
    assert not strict.errors
    assert strict.assessment()["result"] == "PASS"


@pytest.mark.parametrize("mode", ["strict", "scout"])
@pytest.mark.parametrize("rendered", [
    "Alice Wang is not a student at Yale University.",
    "Alice Wang 不是耶鲁大学的学生。",
    "Alice Wang is Dean of Science at Yale University.",
    "Alice Wang 是耶鲁大学的院长。",
    "Alice Wang became a Nobel Prize Laureate at Yale University.",
])
def test_reversed_polarity_and_invented_titles_remain_errors(tmp_path, mode, rendered):
    v = audit(bundle(tmp_path / "case", rendered=rendered), mode)
    assert any("polarity reversal" in e or "unsupported role/honor" in e for e in v.errors), v.errors


def test_negative_source_cannot_be_rendered_as_positive(tmp_path):
    text = "Alice Wang is not a student at Yale University."
    v = audit(bundle(tmp_path / "case", source=text, excerpt=text,
                     rendered="Alice Wang is a student at Yale University."))
    assert any("polarity reversal" in e for e in v.errors)


def test_provenance_caveat_is_not_a_negative_appointment_claim(tmp_path):
    text = "Alice Wang is a student at Yale University. This is not independent confirmation of the appointment."
    v = audit(bundle(tmp_path / "case", rendered=text))
    assert not v.errors


@pytest.mark.parametrize("injection", ["title", "polarity"])
def test_claim_fields_cannot_supply_their_own_evidence(tmp_path, injection):
    text = "Alice Wang is Dean at Yale University." if injection == "title" else "Alice Wang is not a student at Yale University."
    root = bundle(tmp_path / "case", rendered=text)
    path = root / "verified_claims.jsonl"
    claim = json.loads(path.read_text())
    if injection == "title":
        claim["object"] = "Dean at Yale University"
        claim["predicate"] = "holds_position"
    else:
        claim["polarity"] = "negative"
    path.write_text(json.dumps(claim) + "\n")
    seal(root)
    assert audit(root).errors


def test_plan_cannot_be_upgraded_to_completed(tmp_path):
    text = "Alice Wang plans to join Yale University."
    v = audit(bundle(tmp_path / "case", source=text, excerpt=text,
                     rendered="Alice Wang joined Yale University."))
    assert any("planned activity rendered as completed" in e for e in v.errors)


def orcid_record():
    return {"orcid-identifier": {"path": "0000-0000-0000-000X", "host": "orcid.org",
                                "uri": "https://orcid.org/0000-0000-0000-000X"},
            "person": {"name": {"given-names": {"value": "Alice"}, "family-name": {"value": "Wang"}}},
            "activities-summary": {"employments": {"affiliation-group": [{"employment-summary": {
                "organization": {"name": "Yale University"}, "role-title": "Research Assistant"}}]}}}


def test_orcid_owned_activity_inherits_name(tmp_path):
    root = bundle(tmp_path / "case", json.dumps(orcid_record(), indent=2), "Yale University", ".json",
                  rendered="Alice Wang — Yale University")
    assert not audit(root).errors


@pytest.mark.parametrize("mutation", ["other_owner", "other_author"])
def test_orcid_cannot_transfer_another_persons_affiliation(tmp_path, mutation):
    record = orcid_record()
    if mutation == "other_owner":
        record["person"]["name"]["given-names"]["value"] = "Bob"
        record["person"]["name"]["family-name"]["value"] = "Smith"
    else:
        record["activities-summary"] = {"works": [{"author": "Bob Smith", "affiliation": "Yale University"}]}
    v = audit(bundle(tmp_path / "case", json.dumps(record, indent=2), "Yale University", ".json",
                     rendered="Alice Wang — Yale University"))
    assert any("subject" in e and "not grounded" in e for e in v.errors), v.errors


def test_single_subject_interview_with_question_and_first_person_answer(tmp_path):
    text = "I studied at Whittier Regional Vocational High School before attending Yale University."
    source = '<title>Meet Alice Wang</title><h1>Meet Alice Wang</h1><p><strong>Alice, tell us your story?</strong><br>' + text + '</p>'
    root = bundle(tmp_path / "case", source, text, ".html", "Alice Wang — Yale University")
    assert not audit(root).errors


@pytest.mark.parametrize("body", [
    '<h2>Bob Smith</h2><p>I studied at Yale University.</p>',
    '<blockquote><p>I studied at Yale University.</p></blockquote>',
    '<p><q>I studied at Yale University.</q></p>',
    '<p>Bob Smith: I studied at Yale University.</p>',
    '<p>I interviewed Bob Smith at Yale University.</p>',
])
def test_title_is_not_blanket_ownership(tmp_path, body):
    source = '<title>Interview with Alice Wang</title><h1>Alice Wang</h1>' + body
    v = audit(bundle(tmp_path / "case", source, "Yale University", ".html", "Alice Wang — Yale University"))
    assert any("subject" in e and "not grounded" in e for e in v.errors), v.errors


def test_cv_career_section_can_inherit_but_publication_authors_cannot(tmp_path):
    good = "Alice Wang\nCurriculum Vitae\nAppointments\n2025 Research Assistant, Yale University\nPublications\nBob Smith, Other Institute"
    root = bundle(tmp_path / "good", good, "2025 Research Assistant, Yale University", rendered="Alice Wang — Yale University")
    assert not audit(root).errors
    bad = "Alice Wang\nCurriculum Vitae\nPublications\nBob Smith, Yale University"
    v = audit(bundle(tmp_path / "bad", bad, "Bob Smith, Yale University", rendered="Alice Wang — Yale University"))
    assert v.errors


@pytest.mark.parametrize("mutation", ["hash", "missing_file", "phantom_claim", "unknown_source", "wrong_subject"])
def test_lightweight_mode_retains_integrity_and_identity_errors(tmp_path, mutation):
    root = bundle(tmp_path / "case")
    if mutation == "hash":
        path = root / "raw_sources/profile.txt"
        path.write_text(path.read_text() + " CORRUPTED")
    elif mutation == "missing_file":
        (root / "raw_sources/profile.txt").unlink()
    elif mutation == "phantom_claim":
        (root / "recall_report.md").write_text("## 候选附表\n[VCLM-999]\n")
        seal(root)
    elif mutation == "unknown_source":
        (root / "recall_report.md").write_text("## 候选附表\n[SRC-999]\n")
        seal(root)
    else:
        path = root / "verified_claims.jsonl"
        c = json.loads(path.read_text());c["subject"] = "Bob Smith"
        path.write_text(json.dumps(c) + "\n");seal(root)
    assert audit(root).errors


def test_tool_only_research_reports_partial_not_pass(tmp_path):
    (tmp_path / "source_inventory.jsonl").write_text(json.dumps({"source_id": "SRC-01",
        "url": "https://synthetic.scout.invalid/profile", "http_status": None, "capture_method": "tool_text"}) + "\n")
    (tmp_path / "recall_report.md").write_text("## 完整线索与候选附表\nUnresolved profile [SRC-01]\n")
    v = audit(tmp_path)
    assert not v.errors
    result = v.assessment()
    assert result["result"] == "PARTIAL"
    assert result["source_capture"] == "PARTIAL"
    assert result["semantic_review"] == "NOT_PERFORMED_REQUIRES_REVIEW"
    assert audit(tmp_path, "strict").errors


def test_missing_derived_files_do_not_hide_declared_bad_hash(tmp_path):
    root = bundle(tmp_path / "case")
    (root / "manifest.json").unlink()
    (root / "dossier.json").unlink()
    (root / "raw_sources/profile.txt").write_text("Changed source bytes")
    v = audit(root)
    assert v.partial_reasons
    assert any("SHA-256 mismatch" in e for e in v.errors)
    assert v.assessment()["result"] == "FAIL"


def test_legacy_tool_capture_status_is_partial_not_a_fake_http_receipt(tmp_path):
    (tmp_path / "source_inventory.jsonl").write_text(json.dumps({"source_id": "SRC-01",
        "url": "https://synthetic.scout.invalid/profile", "http_status": "tool_fetched"}) + "\n")
    (tmp_path / "recall_report.md").write_text("Unresolved profile [SRC-01]\n")
    v = audit(tmp_path)
    assert not v.errors
    assert v.assessment()["result"] == "PARTIAL"


def test_missing_pdf_parser_leaves_replay_partial(tmp_path, monkeypatch):
    text = "Alice Wang is a student at Yale University."
    stream = f"BT /F1 12 Tf 30 100 Td ({text}) Tj ET".encode()
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    pdf = b"%PDF-1.4\n"
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(pdf));pdf += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 6\n0000000000 65535 f \n"
    pdf += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets[1:])
    pdf += f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    root = bundle(tmp_path / "case", pdf, text, ".pdf", text)
    monkeypatch.setattr(sys.modules[BundleVerifier.__module__], "fitz", None)
    v = audit(root)
    assert not v.errors
    assert v.assessment()["result"] == "PARTIAL"
    assert any("PDF verification" in warning for warning in v.capture_gaps)


def test_source_linked_discovery_rows_need_no_dossier_statements(tmp_path):
    root = bundle(tmp_path / "case")
    with (root / "recall_report.md").open("a") as f:
        f.write("\n| Found work | Attribution | Source |\n|---|---|---|\n")
        for i in range(75):
            f.write(f"| Possible work {i} | PLAUSIBLE | [SRC-01] |\n")
    seal(root)
    v = audit(root)
    assert not v.errors
    dossier = json.loads((root / "dossier.json").read_text())
    assert len(dossier["statements"]) == 1
    assert v.assessment()["semantic_review"] == "NOT_PERFORMED_REQUIRES_REVIEW"


def test_cli_json_exposes_partial_capture_and_semantic_scope(tmp_path):
    (tmp_path / "recall_report.md").write_text("See https://synthetic.scout.invalid/profile; identity unresolved.\n")
    script = Path(__file__).resolve().parents[1] / "scripts/verify_investigation_bundle.py"
    result = subprocess.run([sys.executable, str(script), "--mode", "scout", "--json", "--bundle-dir", str(tmp_path)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assessment = json.loads(result.stdout)
    assert assessment["result"] == "PARTIAL"
    assert assessment["semantic_review"] == "NOT_PERFORMED_REQUIRES_REVIEW"

@pytest.mark.parametrize("field,value", [
    ("status", "INFERRED"), ("claim_class", "inferred"), ("status", "HYPOTHESIS")
])
def test_inferred_with_context_and_verification_path_needs_no_corroboration(tmp_path, field, value):
    root = bundle(tmp_path / "case")
    row = {"lead_id": "LEAD-01", field: value, "inference_basis": "Matching public research topic.",
           "verification_path": "Compare the author IDs in the Yale faculty CV and the publication record.",
           "context_source_ids": ["SRC-01"]}
    (root / "corroborated_leads.jsonl").write_text(json.dumps(row) + "\n")
    with (root / "recall_report.md").open("a") as report:
        report.write('\n## INFERRED\n[LEAD-01](#lead-01) Possible identity match.\n<a id="lead-01"></a>\n')
    seal(root)
    scout = audit(root)
    assert not scout.errors
    assert scout.assessment()["inferred_leads"] == 1
    assert audit(root, "strict").errors


@pytest.mark.parametrize("mutation", ["missing_basis", "missing_path", "vague_path", "unknown_context",
                                      "positive_support", "contradictory_status", "wrong_ledger", "wrong_section"])
def test_inferred_cannot_be_presented_as_fact_or_without_a_check(tmp_path, mutation):
    root = bundle(tmp_path / "case")
    row = {"lead_id": "LEAD-01", "status": "INFERRED", "inference_basis": "Matching project title.",
           "verification_path": "Read the project page and compare author IDs."}
    heading = "INFERRED"
    if mutation == "missing_basis":
        row.pop("inference_basis")
    elif mutation == "missing_path":
        row.pop("verification_path")
    elif mutation == "vague_path":
        row["verification_path"] = "Search the web."
    elif mutation == "unknown_context":
        row["context_source_ids"] = ["SRC-99"]
    elif mutation == "positive_support":
        row["corroborating_source_ids"] = ["SRC-01"]
    elif mutation == "contradictory_status":
        row.update(status="CORROBORATED", claim_class="inferred")
    elif mutation == "wrong_ledger":
        path = root / "verified_claims.jsonl"
        claim = json.loads(path.read_text())
        claim["claim_class"] = "inferred"
        path.write_text(json.dumps(claim))
    elif mutation == "wrong_section":
        heading = "Confirmed"
    (root / "corroborated_leads.jsonl").write_text(json.dumps(row))
    with (root / "recall_report.md").open("a") as report:
        report.write(f'\n## {heading}\n[LEAD-01](#lead-01)\n<a id="lead-01"></a>\n')
    seal(root)
    assert audit(root).assessment()["result"] == "FAIL"


@pytest.mark.parametrize("attach", [True, False])
def test_verified_premise_needs_same_line_inferred_lead(tmp_path, attach):
    root = bundle(tmp_path / "case")
    row = {"lead_id": "LEAD-01", "status": "INFERRED",
           "inference_basis": "The affiliation could be for a different role.",
           "verification_path": "Compare appointment dates on the faculty directory and CV."}
    (root / "corroborated_leads.jsonl").write_text(json.dumps(row))
    with (root / "recall_report.md").open("a") as report:
        gap = " " if attach else "\n"
        report.write(
            '\n## INFERRED\nBased on [VCLM-01](#vclm-01), Alice Wang may be a professor.'
            + gap + '[LEAD-01](#lead-01)\n<a id="lead-01"></a>\n'
        )
    seal(root)
    v = audit(root)
    assert not v.errors if attach else any("same line" in error for error in v.errors)
