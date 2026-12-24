"""Build and validate the 面经-Keeper multi-entry knowledge base.

Usage:
    uv run python interview-kb/build.py --validate
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import textwrap
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

# Ensure sibling import works whether invoked via `python interview-kb/build.py` or module
THIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = THIS_DIR.parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from schema import REAL_SOURCE_TYPES, KBData, load_kb  # noqa: E402

SHARD_MAX_BYTES = 380_000
RECENT_6M_CUTOFF = "2026-06-23"
SVG_CACHE_PATH = THIS_DIR / "data" / "svg_cache.json"


def mermaid_key(code: str) -> str:
    """Deterministic cache key for a Mermaid diagram source block."""
    return hashlib.sha256(code.strip().replace("\r\n", "\n").encode("utf-8")).hexdigest()[:16]


def load_svg_cache(path: Path = SVG_CACHE_PATH) -> dict[str, str]:
    """Load pre-rendered build-time Mermaid -> SVG cache."""
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def render_oral_html(text: str) -> str:
    """Render multi-paragraph oral script markdown (**bold**, `code`) into clean HTML."""
    raw = (text or "").strip().replace("\r\n", "\n")
    if not raw:
        return ""
    paras = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]
    rendered = []
    for p in paras:
        lines_html = "<br>".join(render_inline(ln.strip()) for ln in p.splitlines() if ln.strip())
        rendered.append(f"<p>{lines_html}</p>")
    return "".join(rendered)


def render_inline(text: str) -> str:
    """Render inline markdown (code, bold, italic, links) safely."""
    placeholders: list[str] = []

    def _stash(raw_html: str) -> str:
        idx = len(placeholders)
        placeholders.append(raw_html)
        return f"\x00PH{idx}\x00"

    # Inline code first so contents aren't touched by bold/italic
    def _code_repl(m: re.Match[str]) -> str:
        return _stash(f"<code>{html.escape(m.group(1))}</code>")

    s = re.sub(r"`([^`\n]+)`", _code_repl, text)
    s = html.escape(s)

    # Markdown links [label](url)
    def _link_repl(m: re.Match[str]) -> str:
        label = m.group(1)
        href = m.group(2)
        target = ' target="_blank" rel="noopener noreferrer"' if href.startswith(("http://", "https://")) else ""
        return _stash(f'<a href="{href}"{target}>{label}</a>')

    s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", _link_repl, s)
    # Bold & Italic
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", s)

    for idx, val in enumerate(placeholders):
        s = s.replace(f"\x00PH{idx}\x00", val)
    return s


def _render_fenced_block(
    lang: str,
    raw_code: str,
    svg_cache: dict[str, str] | None = None,
    missing_mermaids: list[str] | None = None,
) -> str:
    """Render a fenced code block (embedding pre-compiled SVG for mermaid)."""
    escaped = html.escape(raw_code)
    if lang == "mermaid":
        cache = svg_cache if svg_cache is not None else load_svg_cache()
        mkey = mermaid_key(raw_code)
        svg_html = cache.get(mkey)
        if svg_html:
            return (
                '<figure class="diagram-card">'
                '<div class="diagram-bar">'
                '<span class="diagram-badge">📐 架构 / 流程图</span>'
                '<div class="diagram-actions">'
                '<button type="button" class="mini-btn zoom-diagram-btn" title="点击全屏放大查看">🔍 放大</button>'
                f'<button type="button" class="mini-copy-btn" data-copy="{html.escape(raw_code, quote=True)}">复制 Mermaid</button>'
                "</div></div>"
                f'<div class="diagram-scroll">{svg_html}</div>'
                '<details class="diagram-src-details"><summary>查看原始 Mermaid 源码</summary>'
                f'<pre class="mermaid-src"><code>{escaped}</code></pre></details>'
                "</figure>"
            )
        if missing_mermaids is not None:
            missing_mermaids.append(mkey)
        return (
            '<div class="mermaid-block">'
            '<div class="code-bar"><span class="code-lang">MERMAID 架构/流程图</span>'
            f'<button type="button" class="mini-copy-btn" data-copy="{html.escape(raw_code, quote=True)}">复制图代码</button></div>'
            f'<pre class="mermaid-src"><code>{escaped}</code></pre>'
            "</div>"
        )
    lang_label = (lang or "text").upper()
    return (
        '<div class="code-block">'
        f'<div class="code-bar"><span class="code-lang">{html.escape(lang_label)}</span>'
        f'<button type="button" class="mini-copy-btn" data-copy="{html.escape(raw_code, quote=True)}">复制代码</button></div>'
        f'<pre><code class="lang-{html.escape(lang or "text")}">{escaped}</code></pre>'
        "</div>"
    )


def render_markdown(
    md_text: str,
    svg_cache: dict[str, str] | None = None,
    missing_mermaids: list[str] | None = None,
) -> str:
    """Deterministic zero-dependency Markdown -> HTML converter for KB answers."""
    cache = svg_cache if svg_cache is not None else load_svg_cache()
    lines = md_text.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Horizontal rule
        if stripped in ("---", "***", "___"):
            out.append('<hr class="section-divider">')
            i += 1
            continue

        # Fenced code block (including mermaid and 4-backtick fences)
        fm = re.match(r"^(`{3,})(.*)$", stripped)
        if fm:
            fence = fm.group(1)
            lang = fm.group(2).strip().lower()
            code_lines: list[str] = []
            i += 1
            while i < n and not re.match(rf"^\s*{re.escape(fence)}\s*$", lines[i]):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            raw_code = "\n".join(code_lines)
            out.append(_render_fenced_block(lang, raw_code, cache, missing_mermaids))
            continue

        # Headings
        hm = re.match(r"^(#{2,5})\s+(.*)$", stripped)
        if hm:
            lvl = len(hm.group(1))
            txt = render_inline(hm.group(2).strip())
            out.append(f'<h{lvl} class="ans-h{lvl}">{txt}</h{lvl}>')
            i += 1
            continue

        # Raw HTML figure/svg block passthrough (authored inline SVGs)
        if stripped.startswith("<figure") or stripped.startswith("<svg") or stripped.startswith('<div class="diagram'):
            html_lines = [line]
            end_tag = "</figure>" if stripped.startswith("<figure") else ("</svg>" if stripped.startswith("<svg") else "</div>")
            i += 1
            while i < n and end_tag not in html_lines[-1]:
                html_lines.append(lines[i])
                i += 1
            out.append("\n".join(html_lines))
            continue

        # Blockquote / Callout
        if stripped.startswith(">"):
            bq_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                bq_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            inner = "<br>".join(render_inline(x) for x in bq_lines if x != "")
            out.append(f'<blockquote class="note-card">{inner}</blockquote>')
            continue

        # Table
        if "|" in stripped and i + 1 < n and re.match(r"^\|?[\s:\-|]+\|?$", lines[i + 1].strip()):
            tbl_lines: list[str] = [stripped]
            i += 2  # skip header + separator
            while i < n and "|" in lines[i] and lines[i].strip():
                tbl_lines.append(lines[i].strip())
                i += 1

            def _split_row(row_str: str) -> list[str]:
                r = row_str.strip()
                if r.startswith("|"):
                    r = r[1:]
                if r.endswith("|"):
                    r = r[:-1]
                return [c.strip() for c in r.split("|")]

            headers = _split_row(tbl_lines[0])
            body_rows = [_split_row(r) for r in tbl_lines[1:]]
            thead = "".join(f"<th>{render_inline(h)}</th>" for h in headers)
            tbody_parts = []
            for r in body_rows:
                cells = "".join(f"<td>{render_inline(c)}</td>" for c in r)
                tbody_parts.append(f"<tr>{cells}</tr>")
            out.append(
                f'<div class="table-wrap"><table><thead><tr>{thead}</tr></thead>'
                f'<tbody>{"".join(tbody_parts)}</tbody></table></div>'
            )
            continue

        # Unordered list (supports nested indented fenced code blocks!)
        if re.match(r"^[-*]\s+", stripped):
            items: list[str] = []
            while i < n:
                cur = lines[i]
                cs = cur.strip()
                if not cur.startswith(("  ", "\t")) and re.match(r"^[-*]\s+", cs):
                    item_txt = re.sub(r"^[-*]\s+", "", cs)
                    items.append(f"<li>{render_inline(item_txt)}</li>")
                    i += 1
                elif cur.startswith(("  ", "\t")) and cs and items:
                    nested_fm = re.match(r"^(`{3,})(.*)$", cs)
                    if nested_fm:
                        nfence = nested_fm.group(1)
                        nlang = nested_fm.group(2).strip().lower()
                        ncode: list[str] = []
                        i += 1
                        while i < n and not re.match(rf"^\s*{re.escape(nfence)}\s*$", lines[i]):
                            ncode.append(lines[i])
                            i += 1
                        if i < n:
                            i += 1
                        dedented = textwrap.dedent("\n".join(ncode))
                        block_html = _render_fenced_block(nlang, dedented, cache, missing_mermaids)
                        items[-1] = items[-1][:-5] + block_html + "</li>"
                    elif re.match(r"^[-*]\s+", cs):
                        sub = re.sub(r"^[-*]\s+", "", cs)
                        items[-1] = items[-1][:-5] + f'<div class="sub-li">• {render_inline(sub)}</div></li>'
                        i += 1
                    elif re.match(r"^\d+\.\s+", cs):
                        items[-1] = items[-1][:-5] + f'<div class="sub-li">{render_inline(cs)}</div></li>'
                        i += 1
                    else:
                        items[-1] = items[-1][:-5] + f"<br>{render_inline(cs)}</li>"
                        i += 1
                else:
                    break
            out.append(f'<ul>{"".join(items)}</ul>')
            continue

        # Ordered list (supports nested indented fenced code blocks!)
        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < n:
                cur = lines[i]
                cs = cur.strip()
                if not cur.startswith(("  ", "\t")) and re.match(r"^\d+\.\s+", cs):
                    item_txt = re.sub(r"^\d+\.\s+", "", cs)
                    items.append(f"<li>{render_inline(item_txt)}</li>")
                    i += 1
                elif cur.startswith(("  ", "\t")) and cs and items:
                    nested_fm = re.match(r"^(`{3,})(.*)$", cs)
                    if nested_fm:
                        nfence = nested_fm.group(1)
                        nlang = nested_fm.group(2).strip().lower()
                        ncode = []
                        i += 1
                        while i < n and not re.match(rf"^\s*{re.escape(nfence)}\s*$", lines[i]):
                            ncode.append(lines[i])
                            i += 1
                        if i < n:
                            i += 1
                        dedented = textwrap.dedent("\n".join(ncode))
                        block_html = _render_fenced_block(nlang, dedented, cache, missing_mermaids)
                        items[-1] = items[-1][:-5] + block_html + "</li>"
                    elif re.match(r"^[-*]\s+", cs):
                        sub = re.sub(r"^[-*]\s+", "", cs)
                        items[-1] = items[-1][:-5] + f'<div class="sub-li">• {render_inline(sub)}</div></li>'
                        i += 1
                    else:
                        items[-1] = items[-1][:-5] + f"<br>{render_inline(cs)}</li>"
                        i += 1
                else:
                    break
            out.append(f'<ol>{"".join(items)}</ol>')
            continue

        # Paragraph
        para_lines = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith(("#", "```", ">", "---", "***"))
                or re.match(r"^[-*]\s+", nxt)
                or re.match(r"^\d+\.\s+", nxt)
                or ("|" in nxt and i + 1 < n and re.match(r"^\|?[\s:\-|]+\|?$", lines[i + 1].strip()))
            ):
                break
            para_lines.append(nxt)
            i += 1
        out.append(f'<p>{render_inline(" ".join(para_lines))}</p>')

    return "\n".join(out)


def compute_metrics_and_enrich(data: KBData) -> dict[str, Any]:
    """Compute deduplicated frequency stats, company rankings, and enriched payloads."""
    unique_notes = [n for n in data.notes if n.get("dedupe_status") == "unique"]
    note_by_id = {n["note_id"]: n for n in data.notes}
    unique_note_ids = {n["note_id"] for n in unique_notes}

    # Build reverse mapping from notes -> questions (deduplicated per unique note_id)
    q_to_note_ids: dict[str, set[str]] = defaultdict(set)
    q_to_phrasings: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for note in unique_notes:
        nid = note["note_id"]
        for rq in note.get("raw_questions") or []:
            mqid = rq.get("mapped_qid")
            if mqid:
                q_to_note_ids[mqid].add(nid)
                q_to_phrasings[mqid].append(
                    {
                        "note_id": nid,
                        "company": note.get("company", "未知"),
                        "role": note.get("role", "未知"),
                        "round": note.get("round", "未知"),
                        "url": note.get("url", ""),
                        "publish_date": note.get("publish_date", "未知"),
                        "original_phrasing": rq.get("text", ""),
                        "context": rq.get("context", ""),
                    }
                )

    for q in data.questions:
        qid = q["id"]
        seen_pairs = {(p["note_id"], p["original_phrasing"]) for p in q_to_phrasings[qid]}
        for ref in q.get("source_refs") or []:
            rnid = ref.get("note_id")
            if rnid in unique_note_ids:
                q_to_note_ids[qid].add(rnid)
                note = note_by_id[rnid]
                phr = ref.get("original_phrasing", "")
                if (rnid, phr) not in seen_pairs:
                    seen_pairs.add((rnid, phr))
                    q_to_phrasings[qid].append(
                        {
                            "note_id": rnid,
                            "company": ref.get("company") or note.get("company", "未知"),
                            "role": ref.get("role") or note.get("role", "未知"),
                            "round": ref.get("round") or note.get("round", "未知"),
                            "url": note.get("url", ""),
                            "publish_date": note.get("publish_date", "未知"),
                            "original_phrasing": phr,
                            "context": "",
                        }
                    )

    # Map chain memberships
    q_to_chains: dict[str, list[str]] = defaultdict(list)
    for ch in data.chains:
        cid = ch["chain_id"]
        for node in ch.get("nodes") or []:
            nqid = node.get("qid")
            if nqid and cid not in q_to_chains[nqid]:
                q_to_chains[nqid].append(cid)

    enriched_meta_questions: list[dict[str, Any]] = []
    content_map: dict[str, dict[str, Any]] = {}
    svg_cache = load_svg_cache()
    missing_mermaids: list[str] = []

    for q in data.questions:
        qid = q["id"]
        stype = q["source_type"]
        nids = sorted(q_to_note_ids[qid])
        # Only REAL_SOURCE_TYPES contribute to real-company interview frequency;
        # derived/extended questions still display inspiring notes transparently without inflating real stats.
        counted_nids = nids if stype in REAL_SOURCE_TYPES else []
        companies = sorted(
            {
                note_by_id[nid].get("company", "未知")
                for nid in counted_nids
                if note_by_id[nid].get("company") and note_by_id[nid].get("company") != "未知"
            }
        )
        recent_6m = sum(
            1
            for nid in counted_nids
            if (note_by_id[nid].get("publish_date", "") >= RECENT_6M_CUTOFF)
            or (note_by_id[nid].get("interview_date", "") >= RECENT_6M_CUTOFF)
        )
        real_freq = len(counted_nids)
        company_count = len(companies)
        is_project_related = q.get("tier1") == "project" or bool(q.get("keeper_refs"))
        priority_score = (
            real_freq * 10
            + company_count * 8
            + recent_6m * 4
            + (6 if is_project_related else 0)
            + (5 if q.get("qtype") == "场景设计题" else 0)
        )

        chains = sorted(set((q.get("chains") or []) + q_to_chains[qid]))
        legacy_qid = q.get("legacy_qid")
        mastery_key = f"keeper-mastery-{legacy_qid}" if legacy_qid else f"keeper-mastery-{qid}"

        meta_item = {
            "id": qid,
            "legacy_qid": legacy_qid,
            "mastery_key": mastery_key,
            "title": q["title"],
            "tier1": q["tier1"],
            "project_id": q.get("project_id"),
            "module": q["module"],
            "subtopic": q.get("subtopic") or "",
            "qtype": q["qtype"],
            "difficulty": q["difficulty"],
            "source_type": stype,
            "real_freq": real_freq,
            "company_count": company_count,
            "companies": companies,
            "recent_6m": recent_6m,
            "priority_score": priority_score,
            "chains": chains,
            "keeper_status": q.get("keeper_status"),
            "keeper_refs": q.get("keeper_refs") or [],
            "quanjie_ref": q.get("quanjie_ref") or "",
            "tags": q.get("tags") or [],
            "search_blob": " ".join(
                [
                    qid,
                    legacy_qid or "",
                    q["title"],
                    q.get("subtopic") or "",
                    q.get("oral_script") or "",
                    " ".join(q.get("tags") or []),
                    " ".join(companies),
                    " ".join(p.get("original_phrasing", "") for p in q_to_phrasings[qid]),
                ]
            ).lower(),
        }
        enriched_meta_questions.append(meta_item)

        oral_raw = q.get("oral_script") or ""
        content_map[qid] = {
            "id": qid,
            "oral_script": oral_raw,
            "oral_html": render_oral_html(oral_raw),
            "body_html": render_markdown(q.get("body_md") or "", svg_cache=svg_cache, missing_mermaids=missing_mermaids),
            "sources": q_to_phrasings[qid],
            "knowledge_cards": q.get("knowledge_cards") or [],
        }

    # Build full interview papers from unique notes
    interviews: list[dict[str, Any]] = []
    for note in unique_notes:
        interviews.append(
            {
                "note_id": note["note_id"],
                "platform": note.get("platform", "小红书"),
                "title": note["title"],
                "url": note["url"],
                "company": note.get("company", "未知"),
                "role": note.get("role", "未知"),
                "round": note.get("round", "未知"),
                "recruit_type": note.get("recruit_type", "未知"),
                "publish_date": note.get("publish_date", "未知"),
                "interview_date": note.get("interview_date", "未知"),
                "has_images": bool(note.get("has_images")),
                "comments_checked": bool(note.get("comments_checked")),
                "mapped_modules": note.get("mapped_modules") or [],
                "raw_questions": note.get("raw_questions") or [],
                "notes": note.get("notes") or "",
            }
        )

    # Knowledge cards rendered
    cards_map: dict[str, dict[str, Any]] = {}
    for card in data.knowledge_cards:
        cid = card["id"]
        cards_map[cid] = {
            "id": cid,
            "title": card.get("title", cid),
            "summary": card.get("summary", ""),
            "body_html": render_markdown(card.get("body_md") or "", svg_cache=svg_cache, missing_mermaids=missing_mermaids),
        }

    # Aggregate statistics (for UI dashboard + 14-metric REPORT.md)
    source_type_counts = Counter(q["source_type"] for q in enriched_meta_questions)
    module_counts = Counter(q["module"] for q in enriched_meta_questions)
    company_counter = Counter(n.get("company", "未知") for n in unique_notes if n.get("company") != "未知")
    role_counter = Counter(n.get("role", "未知") for n in unique_notes if n.get("role") != "未知")
    raw_agent_q_total = sum(
        sum(1 for rq in (n.get("raw_questions") or []) if rq.get("is_agent", True)) for n in unique_notes
    )
    raw_non_agent_q_total = sum(
        sum(1 for rq in (n.get("raw_questions") or []) if not rq.get("is_agent", True)) for n in unique_notes
    )

    stats = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "total_notes_read": len(data.notes),
        "unique_notes_count": len(unique_notes),
        "repost_duplicates_count": len(data.notes) - len(unique_notes),
        "companies_count": len(company_counter),
        "roles_count": len(role_counter),
        "company_distribution": dict(company_counter.most_common()),
        "role_distribution": dict(role_counter.most_common()),
        "raw_agent_questions_count": raw_agent_q_total,
        "raw_non_agent_questions_count": raw_non_agent_q_total,
        "core_questions_count": len(enriched_meta_questions),
        "source_type_counts": dict(source_type_counts),
        "module_counts": dict(module_counts),
        "chains_count": len(data.chains),
        "sample_limited": len(unique_notes) < 15,
    }

    return {
        "stats": stats,
        "taxonomy": data.taxonomy,
        "projects": data.projects,
        "chains": data.chains,
        "interviews": interviews,
        "questions": enriched_meta_questions,
        "content_map": content_map,
        "cards_map": cards_map,
        "missing_mermaids": missing_mermaids,
    }


def write_sharded_js(dist_dir: Path, payload: dict[str, Any]) -> list[str]:
    """Write kb-meta.js and size-bounded kb-content-XX.js shards (< 450 KB each)."""
    dist_dir.mkdir(parents=True, exist_ok=True)
    for old in dist_dir.glob("kb-*.js"):
        old.unlink()

    meta_obj = {
        "stats": payload["stats"],
        "taxonomy": payload["taxonomy"],
        "projects": payload["projects"],
        "chains": payload["chains"],
        "questions": payload["questions"],
        "cards": payload["cards_map"],
    }
    meta_js = "window.KEEPER_KB_META = " + json.dumps(meta_obj, ensure_ascii=False, separators=(",", ":")) + ";\n"
    (dist_dir / "kb-meta.js").write_text(meta_js, encoding="utf-8")

    shard_files: list[str] = ["kb-meta.js"]

    # Shard interviews separately so 100+ notes never exceed the 1 MiB file-size cap
    iv_chunk: list[dict[str, Any]] = []
    iv_bytes = 64
    iv_idx = 1

    def _flush_iv() -> None:
        nonlocal iv_idx, iv_chunk, iv_bytes
        if not iv_chunk:
            return
        fname = f"kb-interviews-{iv_idx:02d}.js"
        js_text = (
            "window.KEEPER_KB_INTERVIEWS = (window.KEEPER_KB_INTERVIEWS || []).concat("
            + json.dumps(iv_chunk, ensure_ascii=False, separators=(",", ":"))
            + ");\n"
        )
        (dist_dir / fname).write_text(js_text, encoding="utf-8")
        shard_files.append(fname)
        iv_idx += 1
        iv_chunk = []
        iv_bytes = 64

    for iv_item in payload["interviews"]:
        entry_bytes = len(json.dumps(iv_item, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        if iv_chunk and iv_bytes + entry_bytes > SHARD_MAX_BYTES:
            _flush_iv()
        iv_chunk.append(iv_item)
        iv_bytes += entry_bytes
    _flush_iv()

    current_chunk: dict[str, Any] = {}
    current_bytes = 64
    shard_idx = 1

    def _flush() -> None:
        nonlocal shard_idx, current_chunk, current_bytes
        if not current_chunk:
            return
        fname = f"kb-content-{shard_idx:02d}.js"
        js_text = (
            "window.KEEPER_KB_CONTENT = Object.assign(window.KEEPER_KB_CONTENT || {}, "
            + json.dumps(current_chunk, ensure_ascii=False, separators=(",", ":"))
            + ");\n"
        )
        (dist_dir / fname).write_text(js_text, encoding="utf-8")
        shard_files.append(fname)
        shard_idx += 1
        current_chunk = {}
        current_bytes = 64

    for qid, cobj in payload["content_map"].items():
        entry_bytes = len(json.dumps({qid: cobj}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        if current_chunk and current_bytes + entry_bytes > SHARD_MAX_BYTES:
            _flush()
        current_chunk[qid] = cobj
        current_bytes += entry_bytes
    _flush()

    return shard_files


def write_html(repo_root: Path, shard_files: list[str], payload: dict[str, Any]) -> None:
    """Render upgraded 面经-Keeper.html from template."""
    tmpl = (repo_root / "interview-kb" / "templates" / "mianjing.html.tmpl").read_text(encoding="utf-8")
    scripts = "\n".join(f'  <script src="./interview-kb/dist/{fname}"></script>' for fname in shard_files)
    total_q = payload["stats"]["core_questions_count"]
    unique_n = payload["stats"]["unique_notes_count"]
    rendered = (
        tmpl.replace("{{KB_DATA_SCRIPTS}}", scripts)
        .replace("{{TOTAL_QUESTIONS}}", str(total_q))
        .replace("{{UNIQUE_NOTES}}", str(unique_n))
    )
    (repo_root / "面经-Keeper.html").write_text(rendered, encoding="utf-8")


def write_markdown_exports(repo_root: Path, data: KBData, payload: dict[str, Any]) -> None:
    """Generate 面经-Keeper.md master index and per-module Markdown exports."""
    exports_dir = repo_root / "interview-kb" / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    for old in exports_dir.glob("*.md"):
        old.unlink()

    stats = payload["stats"]
    q_by_id = {q["id"]: q for q in data.questions}
    meta_by_id = {m["id"]: m for m in payload["questions"]}

    mod_names: dict[str, str] = {}
    for m in data.taxonomy.get("project_modules", []):
        mod_names[m["id"]] = f"项目专项 · {m['name']}"
    for m in data.taxonomy.get("general_modules", []):
        mod_names[m["id"]] = f"{m['code']}. {m['name']}"

    # Group questions by module and export readable Markdown files
    by_module: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for m in payload["questions"]:
        by_module[m["module"]].append(m)

    for mod_id, items in sorted(by_module.items()):
        lines = [f"# {mod_names.get(mod_id, mod_id)}", ""]
        for item in items:
            raw_q = q_by_id[item["id"]]
            lines.append(f"## {item['id']}. {item['title']}")
            lines.append("")
            lines.append(
                f"- **来源类型**：`{item['source_type']}` | **题型**：`{item['qtype']}` | "
                f"**难度**：`{item['difficulty']}` | **独立面经频次**：`{item['real_freq']}` 篇"
                + (f"（{', '.join(item['companies'])}）" if item["companies"] else "")
            )
            if item["keeper_refs"]:
                refs_str = "、".join(f"`{r['path']}`" for r in item["keeper_refs"])
                lines.append(f"- **Keeper 源码定位**：{refs_str}（状态：`{item.get('keeper_status') or '参考'}`）")
            lines.append("")
            lines.append("### 1～2 分钟面试口播")
            lines.append("")
            lines.append(f"> {raw_q.get('oral_script', '')}")
            lines.append("")
            lines.append(raw_q.get("body_md", "").strip())
            lines.append("")
            lines.append("---")
            lines.append("")
        (exports_dir / f"{mod_id}.md").write_text("\n".join(lines), encoding="utf-8")

    # Master 面经-Keeper.md
    top_freq = sorted(
        [m for m in payload["questions"] if m["real_freq"] > 0],
        key=lambda x: (-x["real_freq"], -x["company_count"], -x["priority_score"]),
    )[:15]

    md_lines = [
        "# 面经-Keeper（真实大厂面经驱动 · Agent 面试知识库）",
        "",
        "> **交互式四入口网页版**：直接双击打开 [面经-Keeper.html](面经-Keeper.html)（零后端服务、`file://` 离线即用，支持**知识模块 / 个人项目专项 / 场景设计 / 真实面经原卷 / 高频排行与追问链**、盲测遮罩、掌握打卡与全文检索），与 [导学-Keeper.md](导学-Keeper.md)、[全解-Keeper.md](全解-Keeper.md) 配套使用。",
        "> Java 后端项目专项（仅场景题设计与故障排查）见独立文档：`面经-BlindTalk.md` / `面经-BlindTalk.html`。",
        "",
        "## 一、知识库实时统计总览",
        "",
        "| 统计维度 | 数值 | 说明 |",
        "| :--- | :---: | :--- |",
        f"| 实际阅读小红书笔记数 | **{stats['total_notes_read']}** | 去重后有效独立面经 **{stats['unique_notes_count']}** 篇（剔除转载 {stats['repost_duplicates_count']} 篇） |",
        f"| 覆盖企业 / 岗位数 | **{stats['companies_count']} 家 / {stats['roles_count']} 类** | 以实际采集为准，未知公司不虚构 |",
        f"| 提取原始 Agent 面试题 | **{stats['raw_agent_questions_count']}** | 非 Agent 算法题另行关联 {stats['raw_non_agent_questions_count']} 道 |",
        f"| 语义去重后核心题库 | **{stats['core_questions_count']}** | 单一事实源，支持四入口共享 |",
        f"| 面试连续追问链 | **{stats['chains_count']} 条** | 明确区分真实追问与扩展追问 |",
        "",
        "## 二、高频真题排行（按独立面经样本统计）",
        "",
    ]
    if stats["sample_limited"]:
        md_lines.append("> **样本提示**：当前独立面经样本少于 15 篇，频次仅反映已采集样本分布，不代表全市场统计结论。")
        md_lines.append("")

    if top_freq:
        md_lines.extend(
            [
                "| 排名 | 题号 | 核心问题 | 来源类型 | 独立面经数 | 涉及公司 | 模块导出 |",
                "| :---: | :---: | :--- | :---: | :---: | :--- | :--- |",
            ]
        )
        for rank, item in enumerate(top_freq, 1):
            comps = "、".join(item["companies"]) if item["companies"] else "待核实"
            md_lines.append(
                f"| {rank} | `{item['id']}` | {item['title']} | `{item['source_type']}` | "
                f"**{item['real_freq']}** | {comps} | [{mod_names.get(item['module'], item['module'])}](interview-kb/exports/{item['module']}.md) |"
            )
    else:
        md_lines.append("_暂无绑定真实面经的高频排行数据，待 Stage 2 采集完成后自动生成。_")

    md_lines.extend(["", "## 三、知识库分模块导航（按模块阅读完整深度解析）", ""])
    md_lines.append("### 一级模块一：个人项目专项面经（Keeper 源码深挖）")
    md_lines.append("")
    for m in data.taxonomy.get("project_modules", []):
        cnt = stats["module_counts"].get(m["id"], 0)
        if cnt:
            md_lines.append(
                f"- **[{m['name']}](interview-kb/exports/{m['id']}.md)**（{cnt} 题）— {m['desc']}"
            )

    md_lines.extend(["", "### 一级模块二：Agent 通用技术面经与场景设计", ""])
    for m in data.taxonomy.get("general_modules", []):
        cnt = stats["module_counts"].get(m["id"], 0)
        if cnt:
            md_lines.append(
                f"- **[{m['code']}. {m['name']}](interview-kb/exports/{m['id']}.md)**（{cnt} 题）— {m['desc']}"
            )

    md_lines.extend(
        [
            "",
            "## 四、已收录真实面经原卷台账",
            "",
            "| 编号 | 公司 | 岗位 | 轮次 | 招聘类型 | 发布日期 | Agent 题数 | 原始来源 |",
            "| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :--- |",
        ]
    )
    for iv in payload["interviews"]:
        ag_cnt = sum(1 for rq in iv["raw_questions"] if rq.get("is_agent", True))
        url_cell = f"[查看原帖]({iv['url']})" if iv["url"].startswith("http") else iv["url"]
        md_lines.append(
            f"| `{iv['note_id']}` | {iv['company']} | {iv['role']} | {iv['round']} | "
            f"{iv['recruit_type']} | {iv['publish_date']} | {ag_cnt} | {url_cell} |"
        )

    md_lines.extend(
        [
            "",
            "## 五、详细统计与验收报告",
            "",
            "完整 14 项验收统计（含大厂考察侧重点、Keeper 项目面试风险点与待核实清单）请见：[interview-kb/REPORT.md](interview-kb/REPORT.md)。",
            "",
        ]
    )

    # Also keep a quick-reference summary of chains
    if data.chains:
        md_lines.extend(["## 六、面试连续追问链索引", ""])
        for ch in data.chains:
            nodes_str = " → ".join(
                f"`{nd['qid']}`({'真' if nd['edge_type'] == 'real' else ('起' if nd['edge_type'] == 'root' else '扩')})"
                for nd in ch.get("nodes") or []
            )
            md_lines.append(f"- **{ch['title']}**：{nodes_str}")
        md_lines.append("")

    _ = meta_by_id
    (repo_root / "面经-Keeper.md").write_text("\n".join(md_lines), encoding="utf-8")


def write_report(repo_root: Path, data: KBData, payload: dict[str, Any], shard_files: list[str]) -> None:
    """Write the 14-metric acceptance report to interview-kb/REPORT.md."""
    s = payload["stats"]
    stc = s["source_type_counts"]
    mod_names = {m["id"]: m["name"] for m in data.taxonomy.get("project_modules", [])}
    mod_names.update({m["id"]: f"{m['code']}. {m['name']}" for m in data.taxonomy.get("general_modules", [])})

    # Company focus breakdown
    company_modules: dict[str, Counter[str]] = defaultdict(Counter)
    for iv in payload["interviews"]:
        comp = iv.get("company", "未知")
        if comp == "未知":
            continue
        for mid in iv.get("mapped_modules") or []:
            company_modules[comp][mid] += 1

    top_freq = sorted(
        [m for m in payload["questions"] if m["real_freq"] > 0],
        key=lambda x: (-x["real_freq"], -x["company_count"], -x["priority_score"]),
    )[:20]

    keeper_related = [
        m for m in payload["questions"] if m["tier1"] == "project" or bool(m.get("keeper_refs"))
    ]

    lines = [
        "# 面经-Keeper 采集与建设验收报告（14 项指标）",
        "",
        f"> 自动生成时间：`{s['generated_at']}`（由 `interview-kb/build.py` 基于持久化原始台账与单一事实源题库实时核算，禁止人工虚构数字）。",
        "",
        "## 1～6. 核心采集与题库规模统计",
        "",
        "| 序号 | 验收指标 | 实际统计结果 |",
        "| :---: | :--- | :--- |",
        f"| 1 | 实际阅读的小红书笔记数量 | **{s['total_notes_read']}** 篇 |",
        f"| 2 | 去重后的有效独立面经数量 | **{s['unique_notes_count']}** 篇（剔除转载重复 {s['repost_duplicates_count']} 篇） |",
        f"| 3 | 涉及的企业与岗位数量 | **{s['companies_count']}** 家企业 / **{s['roles_count']}** 类岗位 |",
        f"| 4 | 提取的原始 Agent 面试题数量 | **{s['raw_agent_questions_count']}** 道（另有非 Agent 算法关联题 {s['raw_non_agent_questions_count']} 道） |",
        f"| 5 | 语义去重后的核心问题数量 | **{s['core_questions_count']}** 道 |",
        f"| 6 | 各来源类型题目数量分布 | 真实面经原题 **{stc.get('真实面经原题', 0)}** · 真实面经归纳题 **{stc.get('真实面经归纳题', 0)}** · 项目衍生题 **{stc.get('项目衍生题', 0)}** · 扩展追问题 **{stc.get('扩展追问题', 0)}** · 知识补充题 **{stc.get('知识补充题', 0)}** |",
        "",
        "## 7. 各知识模块的题目分布",
        "",
        "| 知识模块 | 核心题数量 |",
        "| :--- | :---: |",
    ]
    for mid, cnt in sorted(s["module_counts"].items(), key=lambda kv: -kv[1]):
        lines.append(f"| {mod_names.get(mid, mid)} (`{mid}`) | {cnt} |")

    lines.extend(["", "## 8. 高频面试问题排行榜（按独立面经样本数排序）", ""])
    if s["sample_limited"]:
        lines.append("> **样本提示**：当前独立面经样本数不足 15 篇，排行仅反映当前样本，标注为样本有限。")
        lines.append("")
    if top_freq:
        lines.extend(
            [
                "| 排名 | 题号 | 问题 | 独立面经样本数 | 涉及公司 | 来源类型 |",
                "| :---: | :---: | :--- | :---: | :--- | :---: |",
            ]
        )
        for idx, item in enumerate(top_freq, 1):
            lines.append(
                f"| {idx} | `{item['id']}` | {item['title']} | **{item['real_freq']}** | "
                f"{'、'.join(item['companies']) or '待核实'} | `{item['source_type']}` |"
            )
    else:
        lines.append("_暂无绑定真实独立面经的题目。_")

    lines.extend(["", "## 9. 各大厂在 Agent 面试中的考察侧重点", ""])
    if company_modules:
        lines.extend(["| 公司 | 有效面经数 | 高频考察知识模块 |", "| :--- | :---: | :--- |"])
        for comp, cnt in s["company_distribution"].items():
            top_mods = "、".join(mod_names.get(m, m) for m, _ in company_modules[comp].most_common(5))
            lines.append(f"| {comp} | {cnt} | {top_mods or '待归类'} |")
    else:
        lines.append("_待采集大厂真实面经后自动聚合。_")

    lines.extend(["", f"## 10. 与个人项目（Keeper）高度相关的问题（共 {len(keeper_related)} 题）", ""])
    for item in keeper_related[:25]:
        lines.append(
            f"- `{item['id']}` **{item['title']}**（`{item['source_type']}`，状态：`{item.get('keeper_status') or '参考'}`）"
        )

    lines.extend(
        [
            "",
            "## 11. 当前个人项目可能存在的面试风险点",
            "",
            "- **Keeper（Python 多 Agent 项目）**：",
            "  1. **开源底座复用与 Commit 数量追问**：公开仓库提交次数少，需主动清晰拆分底座复用与自研增量边界。",
            "  2. **离线对照口径边界**：四架构对照 6/6 与 6 路并发 100% 拦截基于脚本假模型 + 真实 Git/单测，严禁混淆为线上真实大模型修复率。",
            "  3. **沙箱与单机架构边界**：Git Worktree 仅隔离文件改动非内核沙箱；当前为单机 `asyncio + SQLite WAL`，需准备好向多用户分布式与 Java 后端演进的回答。",
            "  4. **未实现边界**：明确说明不含 Skill 自动提炼自进化闭环，工具渐进披露因评测掉点默认关闭。",
            "- **BlindTalk（Java 后端项目）**：",
            "  1. 所有压测数据（QPS 117.6→848、行锁等待 -94.9%、0 死锁、恢复 28.36s→5.51s）均为本地 Docker 真实中间件受控压测，切勿口误说成生产线上流量。",
            "  2. 独立专项面经见 `面经-BlindTalk.md` / `面经-BlindTalk.html`（仅场景设计 & 故障排查）。",
            "",
            "## 12. 新增和修改的项目文件",
            "",
            "- `interview-kb/schema.py`、`interview-kb/build.py`、`interview-kb/templates/mianjing.html.tmpl`",
            "- `interview-kb/sources/xhs_notes.json`、`interview-kb/data/taxonomy.yaml`、`interview-kb/data/projects.yaml`、`interview-kb/data/chains.yaml`",
            f"- `interview-kb/data/questions/*.md`（共 {s['core_questions_count']} 题）与 `interview-kb/exports/*.md`",
            f"- `interview-kb/dist/` 分片数据包：{', '.join(f'`{f}`' for f in shard_files)}",
            "- 根目录升级产出：`面经-Keeper.html`、`面经-Keeper.md`、`tests/test_interview_kb.py`",
            "",
            "## 13. 项目构建与运行验证结果",
            "",
            "- 构建与校验命令：`uv run python interview-kb/build.py --validate`（Schema、溯源防伪、源码路径、追问链引用 0 错误）。",
            "- 自动化测试：`uv run pytest tests/test_interview_kb.py -v`。",
            "- 离线可用性：双击 `file:///c:/study/keeper/面经-Keeper.html` 零服务端运行，所有产出单文件 `< 1 MB`。",
            "",
            "## 14. 暂时无法获取、无法确认或无法完成的内容",
            "",
        ]
    )
    unverified = [iv for iv in payload["interviews"] if not iv["url"].startswith("http")]
    if unverified:
        for iv in unverified:
            lines.append(f"- `{iv['note_id']}`《{iv['title']}》：{iv['url']}")
    else:
        lines.append("- 所有已收录真实面经均已绑定可核查的原始笔记详情页链接。")
    if s["unique_notes_count"] < 30:
        lines.append(
            f"- 当前有效独立真实面经数为 {s['unique_notes_count']} 篇（目标 30～50 篇，如仍处于采集前置阶段或受平台限流，按实记录不编造凑数）。"
        )
    lines.append("")

    (repo_root / "interview-kb" / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate and build 面经-Keeper KB.")
    parser.add_argument("--validate", action="store_true", help="Fail with exit code 1 on validation errors.")
    parser.add_argument("--check-only", action="store_true", help="Only validate without writing output files.")
    args = parser.parse_args(argv)

    data = load_kb(REPO_ROOT)
    errors = [iss for iss in data.issues if iss.level == "error"]
    warnings = [iss for iss in data.issues if iss.level == "warning"]

    for w in warnings:
        print(f"[WARN] {w.location}: {w.message}", file=sys.stderr)
    for e in errors:
        print(f"[ERROR] {e.location}: {e.message}", file=sys.stderr)

    if errors and (args.validate or args.check_only):
        print(f"Validation failed with {len(errors)} error(s).", file=sys.stderr)
        return 1

    if args.check_only:
        print(f"Validation passed: {len(data.notes)} notes, {len(data.questions)} questions, {len(data.chains)} chains.")
        return 0

    payload = compute_metrics_and_enrich(data)
    if payload["missing_mermaids"] and args.validate:
        print(
            f"Validation failed: {len(payload['missing_mermaids'])} Mermaid diagram(s) missing pre-rendered SVG cache: "
            f"{payload['missing_mermaids'][:5]}",
            file=sys.stderr,
        )
        return 1
    dist_dir = REPO_ROOT / "interview-kb" / "dist"
    shard_files = write_sharded_js(dist_dir, payload)
    write_html(REPO_ROOT, shard_files, payload)
    write_markdown_exports(REPO_ROOT, data, payload)
    write_report(REPO_ROOT, data, payload, shard_files)

    s = payload["stats"]
    print(
        f"Built 面经-Keeper KB successfully: {s['unique_notes_count']} unique notes, "
        f"{s['core_questions_count']} core questions, {s['chains_count']} chains, "
        f"{len(shard_files)} JS bundles."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
