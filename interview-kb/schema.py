"""Schema definitions and strict provenance validator for 面经-Keeper KB."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

VALID_TIER1 = {"project", "general"}
VALID_QTYPES = {
    "基础概念题",
    "底层原理题",
    "技术对比题",
    "工程实践题",
    "故障排查题",
    "场景设计题",
    "项目深挖题",
}
VALID_DIFFICULTIES = {"基础", "进阶", "深入"}
VALID_SOURCE_TYPES = {
    "真实面经原题",
    "真实面经归纳题",
    "项目衍生题",
    "扩展追问题",
    "知识补充题",
}
REAL_SOURCE_TYPES = {"真实面经原题", "真实面经归纳题"}
VALID_KEEPER_STATUS = {"已实现", "存在缺陷", "未实现", "演进方向", "综合"}
VALID_DEDUPE_STATUS = {"unique", "repost_duplicate"}
VALID_EDGE_TYPES = {"root", "real", "extended"}


@dataclass
class ValidationIssue:
    level: str  # "error" | "warning"
    location: str
    message: str


@dataclass
class KBData:
    taxonomy: dict[str, Any]
    projects: dict[str, Any]
    notes: list[dict[str, Any]]
    questions: list[dict[str, Any]]
    chains: list[dict[str, Any]]
    knowledge_cards: list[dict[str, Any]]
    issues: list[ValidationIssue] = field(default_factory=list)


def parse_frontmatter(md_text: str) -> tuple[dict[str, Any], str]:
    """Parse YAML frontmatter from a markdown file."""
    text = md_text.lstrip("\ufeff")
    if not text.startswith("---"):
        raise ValueError("Missing YAML frontmatter delimiter '---'")
    lines = text.splitlines()
    end_idx = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx is None:
        raise ValueError("Unclosed YAML frontmatter delimiter '---'")
    fm_raw = "\n".join(lines[1:end_idx])
    body = "\n".join(lines[end_idx + 1 :]).lstrip("\r\n")
    meta = yaml.safe_load(fm_raw) or {}
    if not isinstance(meta, dict):
        raise ValueError("Frontmatter must be a YAML mapping")
    return meta, body


def load_kb(repo_root: Path) -> KBData:
    """Load all structured KB sources from interview-kb/."""
    kb_root = repo_root / "interview-kb"
    taxonomy = yaml.safe_load((kb_root / "data" / "taxonomy.yaml").read_text(encoding="utf-8"))
    projects = yaml.safe_load((kb_root / "data" / "projects.yaml").read_text(encoding="utf-8"))

    notes_path = kb_root / "sources" / "xhs_notes.json"
    notes_doc = json.loads(notes_path.read_text(encoding="utf-8"))
    notes = notes_doc.get("notes", [])

    chains_path = kb_root / "data" / "chains.yaml"
    chains_doc = yaml.safe_load(chains_path.read_text(encoding="utf-8")) or {}
    chains = chains_doc.get("chains", [])

    questions: list[dict[str, Any]] = []
    q_dir = kb_root / "data" / "questions"
    if q_dir.exists():
        for md_file in sorted(q_dir.rglob("*.md")):
            meta, body = parse_frontmatter(md_file.read_text(encoding="utf-8"))
            meta["_file"] = str(md_file.relative_to(repo_root)).replace("\\", "/")
            meta["body_md"] = body
            questions.append(meta)

    knowledge_cards: list[dict[str, Any]] = []
    kc_dir = kb_root / "data" / "knowledge_cards"
    if kc_dir.exists():
        for md_file in sorted(kc_dir.rglob("*.md")):
            meta, body = parse_frontmatter(md_file.read_text(encoding="utf-8"))
            meta["_file"] = str(md_file.relative_to(repo_root)).replace("\\", "/")
            meta["body_md"] = body
            knowledge_cards.append(meta)

    data = KBData(
        taxonomy=taxonomy,
        projects=projects,
        notes=notes,
        questions=questions,
        chains=chains,
        knowledge_cards=knowledge_cards,
    )
    validate_kb(data, repo_root)
    return data


def validate_kb(data: KBData, repo_root: Path) -> list[ValidationIssue]:
    """Run strict schema, provenance, deduplication, and reference checks."""
    issues = data.issues
    issues.clear()

    valid_project_modules = {m["id"] for m in data.taxonomy.get("project_modules", [])}
    valid_general_modules = {m["id"] for m in data.taxonomy.get("general_modules", [])}
    valid_projects = {p["id"] for p in data.projects.get("projects", [])}
    valid_cards = {c.get("id") for c in data.knowledge_cards}

    # 1. Validate raw notes
    note_map: dict[str, dict[str, Any]] = {}
    unique_note_ids: set[str] = set()
    for idx, note in enumerate(data.notes):
        loc = f"xhs_notes.json[{idx}]"
        nid = note.get("note_id")
        if not nid:
            issues.append(ValidationIssue("error", loc, "Missing note_id"))
            continue
        if nid in note_map:
            issues.append(ValidationIssue("error", loc, f"Duplicate note_id: {nid}"))
        note_map[nid] = note

        for req in ("platform", "title", "url", "company", "role", "round", "dedupe_status"):
            if not note.get(req):
                issues.append(ValidationIssue("error", f"{loc}({nid})", f"Missing required field '{req}'"))

        dstatus = note.get("dedupe_status")
        if dstatus not in VALID_DEDUPE_STATUS:
            issues.append(ValidationIssue("error", f"{loc}({nid})", f"Invalid dedupe_status: {dstatus}"))
        elif dstatus == "unique":
            unique_note_ids.add(nid)
        elif dstatus == "repost_duplicate" and not note.get("duplicate_of"):
            issues.append(ValidationIssue("error", f"{loc}({nid})", "repost_duplicate must specify duplicate_of"))

    # 2. Validate questions
    q_map: dict[str, dict[str, Any]] = {}
    for q in data.questions:
        loc = q.get("_file", "unknown")
        qid = q.get("id")
        if not qid:
            issues.append(ValidationIssue("error", loc, "Missing question 'id'"))
            continue
        if qid in q_map:
            issues.append(ValidationIssue("error", loc, f"Duplicate question id: {qid}"))
        q_map[qid] = q

        for req in ("title", "tier1", "module", "qtype", "difficulty", "source_type", "oral_script"):
            if not q.get(req):
                issues.append(ValidationIssue("error", f"{loc}({qid})", f"Missing required field '{req}'"))

        tier1 = q.get("tier1")
        if tier1 not in VALID_TIER1:
            issues.append(ValidationIssue("error", f"{loc}({qid})", f"Invalid tier1: {tier1}"))
        elif tier1 == "project":
            if q.get("project_id") not in valid_projects:
                issues.append(
                    ValidationIssue("error", f"{loc}({qid})", f"Invalid project_id: {q.get('project_id')}")
                )
            if q.get("module") not in valid_project_modules:
                issues.append(
                    ValidationIssue("error", f"{loc}({qid})", f"Invalid project module: {q.get('module')}")
                )
        else:
            if q.get("module") not in valid_general_modules:
                issues.append(
                    ValidationIssue("error", f"{loc}({qid})", f"Invalid general module: {q.get('module')}")
                )

        if q.get("qtype") not in VALID_QTYPES:
            issues.append(ValidationIssue("error", f"{loc}({qid})", f"Invalid qtype: {q.get('qtype')}"))
        if q.get("difficulty") not in VALID_DIFFICULTIES:
            issues.append(ValidationIssue("error", f"{loc}({qid})", f"Invalid difficulty: {q.get('difficulty')}"))

        stype = q.get("source_type")
        if stype not in VALID_SOURCE_TYPES:
            issues.append(ValidationIssue("error", f"{loc}({qid})", f"Invalid source_type: {stype}"))

        kstatus = q.get("keeper_status")
        if kstatus is not None and kstatus not in VALID_KEEPER_STATUS:
            issues.append(ValidationIssue("error", f"{loc}({qid})", f"Invalid keeper_status: {kstatus}"))

        # Provenance guardrail: real questions MUST bind to >=1 real unique note_id
        srefs = q.get("source_refs") or []
        valid_unique_refs: set[str] = set()
        for ref in srefs:
            rnid = ref.get("note_id")
            if rnid not in note_map:
                issues.append(ValidationIssue("error", f"{loc}({qid})", f"Unknown source note_id: {rnid}"))
            elif rnid in unique_note_ids:
                valid_unique_refs.add(rnid)

        if stype in REAL_SOURCE_TYPES and not valid_unique_refs:
            issues.append(
                ValidationIssue(
                    "error",
                    f"{loc}({qid})",
                    f"source_type='{stype}' requires at least 1 unique note_id in source_refs",
                )
            )

        # Verify repo source code refs exist on disk
        for kref in q.get("keeper_refs") or []:
            rel = kref.get("path", "")
            if rel and (rel.startswith("keeper/") or rel.startswith("benchmarks/") or rel.startswith("tests/")):
                if not (repo_root / rel).exists():
                    issues.append(ValidationIssue("error", f"{loc}({qid})", f"keeper_ref path not found: {rel}"))

        for cid in q.get("knowledge_cards") or []:
            if cid not in valid_cards:
                issues.append(ValidationIssue("error", f"{loc}({qid})", f"Unknown knowledge_card id: {cid}"))

    # 3. Validate raw note question mappings
    for nid, note in note_map.items():
        for rq in note.get("raw_questions") or []:
            mqid = rq.get("mapped_qid")
            if mqid and mqid not in q_map:
                issues.append(
                    ValidationIssue("error", f"xhs_notes.json({nid})", f"raw_question mapped_qid not found: {mqid}")
                )

    # 4. Validate chains
    chain_ids: set[str] = set()
    for ch in data.chains:
        cid = ch.get("chain_id")
        if not cid:
            issues.append(ValidationIssue("error", "chains.yaml", "Missing chain_id"))
            continue
        if cid in chain_ids:
            issues.append(ValidationIssue("error", "chains.yaml", f"Duplicate chain_id: {cid}"))
        chain_ids.add(cid)
        node_qids: set[str] = set()
        for node in ch.get("nodes") or []:
            nqid = node.get("qid")
            if nqid not in q_map:
                issues.append(ValidationIssue("error", f"chains.yaml({cid})", f"Unknown node qid: {nqid}"))
            etype = node.get("edge_type")
            if etype not in VALID_EDGE_TYPES:
                issues.append(ValidationIssue("error", f"chains.yaml({cid})", f"Invalid edge_type: {etype}"))
            fqid = node.get("from_qid")
            if fqid and fqid not in node_qids and fqid not in q_map:
                issues.append(ValidationIssue("error", f"chains.yaml({cid})", f"Unknown from_qid: {fqid}"))
            if nqid:
                node_qids.add(nqid)

    for q in data.questions:
        for cid in q.get("chains") or []:
            if cid not in chain_ids:
                issues.append(
                    ValidationIssue("error", f"{q.get('_file')}({q.get('id')})", f"Unknown chain_id: {cid}")
                )

    return issues
