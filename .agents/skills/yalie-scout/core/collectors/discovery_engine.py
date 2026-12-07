"""
discovery_engine.py
Universal Agent Discovery Engine (V7.0).
Executes parameter-driven public search queries across general search engines
and academic registries. Outputs discovery_results.jsonl without target-specific hardcoding.
"""

import base64
import html
import json
import re
import time
import unicodedata
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import requests
from bs4 import BeautifulSoup

from .base import SSRFSecurityError, safe_fetch


def extract_significant_tokens(clues: List[str]) -> List[str]:
    """Extracts non-stopword alphanumeric search tokens from clues."""
    stop_words = {
        "currently", "at", "the", "in", "of", "and", "or", "for", "with",
        "to", "from", "by", "on", "as", "is", "was", "are", "were", "a", "an"
    }
    tokens = []
    seen = set()
    for c in clues:
        clean = re.sub(r"[^\w\s-]", " ", c)
        for part in clean.split():
            tok = part.strip()
            tok_norm = tok.lower().replace("-", "")
            if len(tok) >= 2 and tok_norm not in stop_words and tok_norm not in seen:
                seen.add(tok_norm)
                tokens.append(tok)
    return tokens


def name_variants(name: str, aliases: Tuple[str, ...] = ()) -> List[str]:
    """Return search strings only; never use them to establish identity."""
    variants = []
    seen = set()

    def add(value: str):
        value = " ".join(unicodedata.normalize("NFKC", value).replace('"', '').split())
        key = value.casefold()
        if value and key not in seen:
            seen.add(key)
            variants.append(value)

    for value in (name, *aliases):
        add(value)
    for value in tuple(variants):
        han = "".join(value.split())
        if re.fullmatch(r"[\u3400-\u9fff]{2,}", han):
            add(han)
            try:
                from pypinyin import Style, lazy_pinyin
            except ImportError:
                continue
            syllables = lazy_pinyin(han, style=Style.NORMAL)
            surname_length = 2 if han[:2] in {"欧阳", "司马", "诸葛", "上官", "司徒", "夏侯", "皇甫", "令狐"} else 1
            surname = "".join(syllables[:surname_length])
            given = "".join(syllables[surname_length:])
            if surname and given:
                add(f"{surname} {given}")
                add(f"{given} {surname}")
            continue
        parts = value.split()
        if len(parts) == 2 and all(re.fullmatch(r"[a-zA-Z][a-zA-Z'-]*", part) for part in parts):
            add(f"{parts[1]} {parts[0]}")
        if "-" in value:
            add(value.replace("-", " "))
            add(value.replace("-", ""))
    return variants


YALE_SITES = ("yale.edu", "courses.yale.edu", "elischolar.library.yale.edu",
              "isps.yale.edu", "cowles.yale.edu", "macmillan.yale.edu", "city.yale.edu",
              "ventures.yale.edu", "yaledailynews.com")


SCHOLARLY_API_FAMILIES = ("OpenAlex Authors", "Crossref Works", "ORCID Public Search")


def scholarly_request(provider: str, name: str, limit: int):
    if provider == "OpenAlex Authors":
        return "https://api.openalex.org/authors", {"search": name, "per_page": limit}
    if provider == "Crossref Works":
        return "https://api.crossref.org/works", {"query.author": name, "rows": limit}
    if provider == "ORCID Public Search":
        escaped = name.replace("\\", "\\\\").replace('"', '\\"')
        return "https://pub.orcid.org/v3.0/expanded-search/", {
            "q": f'credit-name:"{escaped}" OR given-and-family-names:"{escaped}"', "rows": limit,
        }
    raise ValueError("Unknown scholarly provider")


def scholarly_records(provider: str, payload: dict, limit: int):
    """Project only bibliographic and professional fields into discovery leads."""
    if provider == "OpenAlex Authors":
        rows = payload["results"]
    elif provider == "Crossref Works":
        rows = payload["message"]["items"]
    else:
        # The public API may omit expanded-result for an explicit zero count.
        rows = payload.get("expanded-result", [] if payload.get("num-found") == 0 else None)
    if not isinstance(rows, list):
        raise ValueError("Unexpected scholarly API response schema")

    records = []
    for row in rows[:limit]:
        if not isinstance(row, dict):
            continue
        if provider == "OpenAlex Authors":
            match = re.fullmatch(r"https://openalex\.org/(A\d+)", str(row.get("id", "")))
            if not match:
                continue
            url, identifier = match[0], match[1]
            title = row.get("display_name")
            affiliations = [inst.get("display_name") for inst in row.get("last_known_institutions") or []
                            if isinstance(inst, dict)]
        elif provider == "Crossref Works":
            identifier = str(row.get("DOI") or "").strip().lower()
            if not re.fullmatch(r"10\.\d{4,9}/[^\s]+", identifier):
                continue
            url = "https://doi.org/" + urllib.parse.quote(identifier, safe="/")
            titles = row.get("title")
            title = titles[0] if isinstance(titles, list) and titles else identifier
            affiliations = [" ".join(filter(None, (str(author.get("given") or ""), str(author.get("family") or ""))))
                            for author in row.get("author") or [] if isinstance(author, dict)]
        else:
            identifier = str(row.get("orcid-id") or "")
            if not re.fullmatch(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", identifier):
                continue
            url = "https://orcid.org/" + identifier
            title = row.get("credit-name") or " ".join(
                str(row.get(part) or "") for part in ("given-names", "family-names")).strip()
            affiliations = row.get("institution-name") or []
        context = [item[:160] for item in affiliations[:8] if isinstance(item, str) and item.strip()]
        title = str(title or identifier)[:180]
        records.append({"url": url, "title": title, "snippet": " | ".join([title, *context]),
                        "metadata": {"provider": provider, "identifier": identifier,
                                     "attribution": "UNRESOLVED", "evidence_use": "DISCOVERY_ONLY"}})
    return records


class UniversalDiscoveryEngine:
    """
    Executes automated query-family exploration and discovery.
    Stops at the query budget. The default legacy mode also honors stagnation.
    """

    def __init__(self, query_budget: int = 30, *, aliases: Tuple[str, ...] = (),
                 yale_ecosystem: bool = False, local_recall: bool = False):
        self.query_budget = query_budget
        self.aliases = aliases
        self.yale_ecosystem = yale_ecosystem
        self.local_recall = local_recall
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        self.discovery_records: List[Dict[str, Any]] = []
        self.discovered_urls: Set[str] = set()
        self.query_logs: List[Dict[str, Any]] = []
        self.last_search_attempts: List[Dict[str, Any]] = []

    def generate_query_families(self, name: str, clues: List[str]) -> List[Tuple[str, List[str]]]:
        """
        Generates standard query families driven entirely by target name and clues.
        Zero target-specific branches.
        """
        norm_name, *variants = name_variants(name, self.aliases)
        sig_tokens = extract_significant_tokens(clues)

        families: List[Tuple[str, List[str]]] = []

        # Family 1: Exact Name Base
        families.append(("NAME_BASE", [f'"{norm_name}"']))

        # Family 2: Name + Individual Clues
        f2_queries = []
        for c in clues:
            c_clean = c.strip()
            if c_clean:
                f2_queries.append(f'"{norm_name}" {c_clean}')
                if "-" in c_clean:
                    f2_queries.append(f'"{norm_name}" {c_clean.replace("-", " ")}')
                    f2_queries.append(f'"{norm_name}" {c_clean.replace("-", "")}')
        if f2_queries:
            families.append(("NAME_CLUES", f2_queries[:5]))

        # Family 3: Name + Multi-Token Combinations
        if len(sig_tokens) >= 2:
            f3_queries = [
                f'"{norm_name}" {" ".join(sig_tokens[:2])}',
            ]
            if len(sig_tokens) >= 3:
                f3_queries.append(f'"{norm_name}" {sig_tokens[0]} {sig_tokens[2]}')
            families.append(("NAME_MULTI_CLUES", f3_queries))

        # Family 4: Name + Career / Academic Roles
        families.append(("NAME_ROLES", [
            f'"{norm_name}" "faculty" OR "fellow" OR "student" OR "researcher"',
            f'"{norm_name}" "professor" OR "scientist" OR "postdoc"',
        ]))

        # Family 5: Name + Curriculum Vitae / Bio
        families.append(("NAME_BIO", [
            f'"{norm_name}" "curriculum vitae" OR "resume" OR "bio"',
        ]))

        if variants:
            suffix = " ".join(sig_tokens[:2])
            families.insert(1, ("NAME_VARIANTS", [f'"{variant}"' for variant in variants] +
                              [f'"{variant}" {suffix}' for variant in variants if suffix]))
        yale_context = self.yale_ecosystem or any(
            re.search(r"\byale\b|耶鲁", clue, re.IGNORECASE) for clue in clues
        )
        if yale_context:
            families.append(("GREATER_YALE", [f'site:{site} "{norm_name}"' for site in YALE_SITES]))
        if self.local_recall:
            families[1:1] = [(provider, [norm_name, *variants]) for provider in SCHOLARLY_API_FAMILIES]
            families.append(("PROFESSIONAL_REGISTRY", [
                f'"{norm_name}" ("professional license" OR "license verification")',
                f'"{norm_name}" ("corporate registry" OR "company filing")',
            ]))
        if self.local_recall or yale_context:
            seen_queries = set()
            scheduled = []
            for index in range(max(len(queries) for _, queries in families)):
                for family, queries in families:
                    if index >= len(queries):
                        continue
                    query = queries[index]
                    key = (family if family in SCHOLARLY_API_FAMILIES else "web", query)
                    if key not in seen_queries:
                        seen_queries.add(key)
                        scheduled.append((family, [query]))
            return scheduled
        return families

    def search_web_endpoint(self, query: str, max_results: int = 10) -> Tuple[List[Dict[str, str]], str, Optional[str]]:
        """
        Executes a real public web search using standard search engines.
        Returns: (results, status, error_details)
        status: 'COMPLETED', 'BLOCKED', or 'FAILED'
        """
        self.last_search_attempts = []
        endpoints = [
            ("Bing", "https://www.bing.com/search?q=" + urllib.parse.quote(query), "GET", None),
            ("DuckDuckGo", "https://html.duckduckgo.com/html/", "POST",
             urllib.parse.urlencode({"q": query}).encode("utf-8")),
        ]
        for engine, url, method, data in endpoints:
            attempt = {"engine": engine, "url": url, "method": method, "http_status": None}
            self.last_search_attempts.append(attempt)
            try:
                headers = dict(self.headers)
                if engine == "DuckDuckGo":
                    headers.update({
                        "Referer": "https://html.duckduckgo.com/",
                        "Content-Type": "application/x-www-form-urlencoded",
                    })
                response = safe_fetch(url, timeout=8, method=method, data=data, headers=headers)
                attempt["http_status"] = response.status_code
                if response.status_code != 200:
                    attempt["status"] = "BLOCKED" if response.status_code in (401, 403, 429) else "FAILED"
                    attempt["error"] = f"HTTP {response.status_code}"
                    continue
                html_txt = response.content.decode("utf-8", errors="replace")
                results = []
                if engine == "Bing":
                    matches = re.finditer(
                        r'<h2[^>]*><a[^>]+href=\"(https?://[^\"]+)\"[^>]*>(.*?)</a></h2>(?:.*?<p[^>]*>(.*?)</p>)?',
                        html_txt, re.DOTALL,
                    )
                    for match in matches:
                        raw_href = html.unescape(match.group(1))
                        target_url = raw_href
                        encoded = re.search(r"[?&]u=a1([a-zA-Z0-9_-]+)", raw_href)
                        if encoded:
                            b64 = encoded.group(1).replace("-", "+").replace("_", "/")
                            try:
                                target_url = base64.b64decode(b64 + "=" * (-len(b64) % 4)).decode("utf-8")
                            except (ValueError, UnicodeError):
                                pass
                        title = html.unescape(re.sub(r"<[^>]+>", "", match.group(2))).strip()
                        snippet = html.unescape(re.sub(r"<[^>]+>", "", match.group(3) or "")).strip()
                        if target_url.startswith(("http://", "https://")):
                            results.append({"url": target_url, "title": title[:120], "snippet": snippet or title})
                        if len(results) >= max_results:
                            break
                else:
                    soup = BeautifulSoup(html_txt, "html.parser")
                    by_url = {}
                    snippets = {}
                    for node in soup.select("a.result__a, .result__snippet"):
                        link = node if node.name == "a" and node.get("href") else None
                        if link is None:
                            container = node.find_parent(class_="result")
                            link = container.select_one("a.result__a[href]") if container else None
                        if link is None:
                            continue
                        raw_href = link.get("href", "")
                        target_url = urllib.parse.parse_qs(urllib.parse.urlparse(raw_href).query).get(
                            "uddg", [raw_href]
                        )[0]
                        if not target_url.startswith(("http://", "https://")):
                            continue
                        text = node.get_text(" ", strip=True)
                        if not text:
                            continue
                        if target_url not in by_url:
                            if len(results) >= max_results:
                                continue
                            by_url[target_url] = {"url": target_url, "title": "", "snippet": ""}
                            results.append(by_url[target_url])
                        item = by_url[target_url]
                        if "result__a" in node.get("class", []):
                            item["title"] = text[:120]
                        else:
                            if len(text) > len(snippets.get(target_url, "")):
                                snippets[target_url] = text
                        item["snippet"] = snippets.get(target_url) or item["title"]
                    for item in results:
                        if not item["title"]:
                            item["title"] = item["snippet"][:120]
                if results:
                    attempt["status"] = "COMPLETED"
                    attempt["results_count"] = len(results)
                    return results, "COMPLETED", None
                if re.search(r"\bno results found\b|\bthere are no results for\b|class=[\"']no-results",
                             html_txt, re.IGNORECASE):
                    attempt["status"] = "NO_RESULTS"
                else:
                    attempt["status"] = "FAILED"
                    attempt["error"] = "HTTP 200 but no recognized result or empty-result marker"
            except (requests.RequestException, SSRFSecurityError, OSError, ValueError) as exc:
                attempt["status"] = "BLOCKED" if isinstance(exc, SSRFSecurityError) else "FAILED"
                attempt["error"] = f"{type(exc).__name__}: {exc}"

        errors = "; ".join(
            f"{attempt['engine']}: {attempt['error']}" for attempt in self.last_search_attempts
            if attempt.get("error")
        ) or None
        if any(attempt["status"] == "NO_RESULTS" for attempt in self.last_search_attempts):
            return [], "COMPLETED", errors
        if all(attempt["status"] == "BLOCKED" for attempt in self.last_search_attempts):
            return [], "BLOCKED", errors
        return [], "FAILED", errors

    def search_scholarly_endpoint(self, provider: str, name: str, max_results: int = 10):
        base, params = scholarly_request(provider, name, max_results)
        url = base + "?" + urllib.parse.urlencode(params)
        attempt = {"engine": provider, "url": url, "method": "GET", "http_status": None}
        self.last_search_attempts = [attempt]
        try:
            response = safe_fetch(
                url, timeout=8, max_response_bytes=2 * 1024 * 1024,
                headers={"User-Agent": "YalieScout/1.2 (scholarly discovery)", "Accept": "application/json"},
            )
            attempt["http_status"] = response.status_code
            if response.status_code != 200:
                status = "BLOCKED" if response.status_code in (401, 403, 429) else "FAILED"
                error = f"HTTP {response.status_code}"
            else:
                data = scholarly_records(provider, json.loads(response.content), max_results)
                attempt.update(status="COMPLETED" if data else "NO_RESULTS", results_count=len(data))
                return data, "COMPLETED", None
        except SSRFSecurityError as exc:
            status, error = "BLOCKED", f"{type(exc).__name__}: {exc}"
        except (requests.RequestException, OSError, ValueError, AttributeError, KeyError, TypeError) as exc:
            status, error = "FAILED", f"{type(exc).__name__}: {exc}"
        attempt.update(status=status, error=error, results_count=0)
        return [], status, error

    def run_discovery(
        self,
        name: str,
        clues: List[str],
        output_dir: Path,
        preloaded_file: Optional[Path] = None,
        force_live: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        Runs the discovery process and emits discovery_results.jsonl.
        Only reuses preloaded discovery file if explicitly provided and force_live is False.
        """
        output_dir.mkdir(parents=True, exist_ok=True)
        results_file = output_dir / "discovery_results.jsonl"

        if not force_live and preloaded_file is not None:
            input_bytes = preloaded_file.read_bytes()
            for line_number, line in enumerate(input_bytes.decode("utf-8").splitlines(), 1):
                line = line.strip()
                if line:
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise ValueError(f"Invalid discovery record at line {line_number}") from exc
                    if not isinstance(rec, dict) or not isinstance(rec.get("url"), str) or not rec["url"]:
                        raise ValueError(f"Discovery record at line {line_number} needs a URL")
                    if rec["url"] not in self.discovered_urls:
                        self.discovered_urls.add(rec["url"])
                        self.discovery_records.append(rec)
            with results_file.open("xb") as output:
                output.write(input_bytes)
            self.query_logs.append({
                "backend": "CuratedDiscovery",
                "query_text": str(preloaded_file),
                "executed_at": datetime.now(timezone.utc).isoformat(),
                "status": "LOADED",
                "results_count": len(self.discovery_records),
            })
            return self.discovery_records

        families = self.generate_query_families(name, clues)
        attempted_scholarly = set()
        fallback_scheduled = self.local_recall
        fallback_pending = []
        consecutive_stagnant_families = 0
        total_queries = 0

        family_index = 0
        while family_index < len(families) or fallback_pending:
            if fallback_pending:
                fam_name, queries = fallback_pending.pop(0)
            else:
                fam_name, queries = families[family_index]
                family_index += 1
            new_in_family = 0
            for q in queries:
                if total_queries >= self.query_budget:
                    break
                total_queries += 1
                direct = fam_name in SCHOLARLY_API_FAMILIES
                if direct:
                    attempted_scholarly.add(fam_name)
                    search_res, q_status, q_err = self.search_scholarly_endpoint(fam_name, q)
                else:
                    search_res, q_status, q_err = self.search_web_endpoint(q, max_results=10)
                    if not fallback_scheduled and q_status in {"BLOCKED", "FAILED"}:
                        fallback_scheduled = True
                        fallback_pending.extend((provider, [name]) for provider in SCHOLARLY_API_FAMILIES)
                q_log = {
                    "backend": fam_name if direct else "DiscoveryWebSearch",
                    "query_family": fam_name,
                    "query_text": q,
                    "executed_at": datetime.now(timezone.utc).isoformat(),
                    "status": q_status,
                    "results_count": len(search_res),
                    "attempts": list(self.last_search_attempts),
                }
                if q_err:
                    q_log["error"] = q_err
                self.query_logs.append(q_log)
                for rank, res in enumerate(search_res, 1):
                    url = res["url"]
                    if url not in self.discovered_urls:
                        self.discovered_urls.add(url)
                        new_in_family += 1

                        c_id = None if direct else "CAND-01"
                        rationale = f"Discovered via search query '{q}'"
                        if any(tok.lower() in res["snippet"].lower() for tok in extract_significant_tokens(clues)):
                            rationale += " with clue token match."
                        else:
                            rationale += " (general name occurrence)."

                        record = {
                            "query": q,
                            "rank": rank,
                            "url": url,
                            "title": res["title"],
                            "snippet": res["snippet"],
                            "candidate_identity": c_id,
                            "relevance_rationale": rationale,
                            "discovered_at": datetime.now(timezone.utc).isoformat(),
                        }
                        if direct:
                            record["metadata"] = res["metadata"]
                        self.discovery_records.append(record)

                time.sleep(0.5)

            if new_in_family == 0:
                consecutive_stagnant_families += 1
            else:
                consecutive_stagnant_families = 0

            if (not fallback_pending and not self.local_recall and not self.yale_ecosystem
                    and not any(family == "GREATER_YALE" for family, _ in families)
                    and consecutive_stagnant_families >= 3):
                break
            if total_queries >= self.query_budget:
                break

        if fallback_scheduled:
            for provider in SCHOLARLY_API_FAMILIES:
                if provider not in attempted_scholarly:
                    self.query_logs.append({
                        "backend": provider, "query_family": provider, "query_text": name,
                        "executed_at": datetime.now(timezone.utc).isoformat(),
                        "status": "SKIPPED_BUDGET_EXHAUSTED", "results_count": 0,
                    })

        with open(results_file, "x", encoding="utf-8") as f:
            for rec in self.discovery_records:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

        return self.discovery_records
