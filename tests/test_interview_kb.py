"""Automated schema, provenance, deduplication, and build checks for 面经-Keeper KB."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
KB_DIR = REPO_ROOT / "interview-kb"
if str(KB_DIR) not in sys.path:
    sys.path.insert(0, str(KB_DIR))

from build import compute_metrics_and_enrich  # noqa: E402
from schema import REAL_SOURCE_TYPES, load_kb  # noqa: E402


def test_kb_schema_and_provenance_valid() -> None:
    """All notes, questions, chains, and Keeper source refs must pass strict validation."""
    data = load_kb(REPO_ROOT)
    errors = [i for i in data.issues if i.level == "error"]
    assert not errors, f"KB validation errors: {errors}"
    assert len(data.notes) >= 1
    assert len(data.questions) >= 18


def test_no_fabricated_real_interview_questions() -> None:
    """Every question marked as real interview original/synthesized must bind to >=1 unique note."""
    data = load_kb(REPO_ROOT)
    unique_ids = {n["note_id"] for n in data.notes if n.get("dedupe_status") == "unique"}
    payload = compute_metrics_and_enrich(data)
    for q in payload["questions"]:
        if q["source_type"] in REAL_SOURCE_TYPES:
            assert q["real_freq"] >= 1, f"{q['id']} marked {q['source_type']} but real_freq=0"
    for q in data.questions:
        if q["source_type"] in REAL_SOURCE_TYPES:
            refs = {r["note_id"] for r in (q.get("source_refs") or [])}
            assert refs & unique_ids, f"{q['id']} has no unique source note"


def test_build_and_file_size_limits() -> None:
    """build.py --validate succeeds and all generated outputs stay strictly under 1024 KiB."""
    proc = subprocess.run(
        [sys.executable, str(KB_DIR / "build.py"), "--validate"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"build.py failed:\n{proc.stdout}\n{proc.stderr}"

    max_bytes = 1024 * 1024
    targets = [
        REPO_ROOT / "面经-Keeper.html",
        REPO_ROOT / "面经-Keeper.md",
        KB_DIR / "REPORT.md",
        KB_DIR / "data" / "svg_cache.json",
        *(KB_DIR / "dist").glob("kb-*.js"),
    ]
    assert len(targets) >= 5
    for path in targets:
        assert path.exists(), f"Missing build artifact: {path}"
        assert path.stat().st_size < max_bytes, f"File exceeds 1 MiB limit: {path} ({path.stat().st_size} B)"


def test_all_diagrams_rendered_as_svg_and_no_markdown_leaks() -> None:
    """Ensure every Mermaid block compiles to inline SVG and no raw ** or ``` leaks into rendered HTML."""
    import re

    data = load_kb(REPO_ROOT)
    payload = compute_metrics_and_enrich(data)
    assert not payload["missing_mermaids"], f"Unrendered mermaid keys: {payload['missing_mermaids']}"

    svg_count = 0
    for qid, c in payload["content_map"].items():
        for field in ("oral_html", "body_html"):
            h = c.get(field) or ""
            assert 'class="mermaid-block"' not in h, f"{qid}.{field} still contains raw mermaid-block"
            svg_count += h.count('class="mermaid-svg"')
            # Strip code/pre blocks and HTML tag attributes before scanning visible text
            visible = re.sub(r"<pre[^>]*>.*?</pre>", "", h, flags=re.S)
            visible = re.sub(r"<code[^>]*>.*?</code>", "", visible, flags=re.S)
            visible = re.sub(r"<[^>]+>", " ", visible)
            assert "**" not in visible, f"{qid}.{field} leaked raw bold marker **"
            assert "```" not in visible, f"{qid}.{field} leaked raw code fence ```"

    for cid, card in payload["cards_map"].items():
        h = card.get("body_html") or ""
        assert 'class="mermaid-block"' not in h, f"Card {cid} still contains raw mermaid-block"
        svg_count += h.count('class="mermaid-svg"')

    assert svg_count >= 78, f"Expected >= 78 embedded SVGs across Keeper KB, got {svg_count}"
