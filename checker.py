#!/usr/bin/env python3
"""
Citation Checker — 論文引用自動校對工具
Usage: python checker.py <manuscript.md> <pdf_folder> [--html]
"""
import re, sys, json, argparse, textwrap
from pathlib import Path
from datetime import datetime

# ── Phase 1: Extract citations ────────────────────────────────────────────────

def load_text(path: Path) -> str:
    if path.suffix == ".docx":
        import docx
        return "\n".join(p.text for p in docx.Document(path).paragraphs)
    return path.read_text(encoding="utf-8")

def extract_citations(text: str) -> list[dict]:
    """
    Find every sentence containing [N] or [N,M,...] citation markers.
    Returns list of {sentence, refs: [int]}
    """
    # Split into sentences (naive but sufficient for academic prose)
    sentences = re.split(r'(?<=[.!?])\s+', text)
    results = []
    for sent in sentences:
        refs = re.findall(r'\[(\d+(?:,\s*\d+)*)\]', sent)
        if not refs:
            continue
        ref_nums = []
        for r in refs:
            ref_nums.extend(int(x.strip()) for x in r.split(","))
        results.append({"sentence": sent.strip(), "refs": sorted(set(ref_nums))})
    return results

def match_pdfs(pdf_folder: Path, ref_nums: list[int]) -> dict[int, str]:
    """
    Match reference numbers to PDF files.
    Naming convention: <N>.pdf, ref<N>.pdf, [N].pdf, or any PDF containing the number.
    Returns {ref_num: pdf_text_excerpt}
    """
    pdfs = list(pdf_folder.glob("*.pdf"))
    matched = {}
    for num in ref_nums:
        # Try common naming patterns
        candidates = [
            pdf_folder / f"{num}.pdf",
            pdf_folder / f"ref{num}.pdf",
            pdf_folder / f"[{num}].pdf",
        ]
        found = next((p for p in candidates if p.exists()), None)
        if not found:
            # Fallback: find PDF whose stem contains the number
            found = next((p for p in pdfs if re.search(rf'\b{num}\b', p.stem)), None)
        if found:
            matched[num] = extract_pdf_text(found)
    return matched

def extract_pdf_text(pdf_path: Path, max_chars: int = 8000) -> str:
    try:
        import fitz  # pymupdf
        doc = fitz.open(str(pdf_path))
        text = "".join(page.get_text() for page in doc)
        return text[:max_chars]
    except Exception as e:
        return f"[PDF read error: {e}]"

# ── Phase 2: Multi-agent debate ───────────────────────────────────────────────

AGENT_IDS = {
    "proof_author": "鼠小弟",
    "criticizer":   "新聞鼠",
    "judge":        "研究鼠",
}

def ask_agent(agent: str, prompt: str) -> str:
    """
    Call another mouse agent via the collab MCP tool.
    In production this is replaced by the actual MCP ask_agent call.
    For CLI use, we fall back to a stub that prints the prompt.
    """
    # When running inside the agent broker, this function is monkey-patched
    # by the broker to use the real ask_agent MCP tool.
    raise NotImplementedError("ask_agent must be injected by the broker runtime")

def build_proof_prompt(sentence: str, pdf_texts: dict[int, str]) -> str:
    refs_block = "\n\n".join(
        f"=== Reference [{n}] ===\n{t}" for n, t in pdf_texts.items()
    )
    return textwrap.dedent(f"""
        You are the **Proof-author** in a citation verification task.
        Your job: find evidence in the reference texts that SUPPORTS the manuscript sentence.

        Manuscript sentence:
        > {sentence}

        Reference texts:
        {refs_block}

        Reply in JSON only:
        {{
          "judgement": "TRUE" | "UNCERTAIN" | "FALSE",
          "confidence": <0-5>,
          "rationale": "<one paragraph>",
          "supporting_sentences": ["<quote1>", ...]
        }}
    """).strip()

def build_criticizer_prompt(sentence: str, pdf_texts: dict[int, str]) -> str:
    refs_block = "\n\n".join(
        f"=== Reference [{n}] ===\n{t}" for n, t in pdf_texts.items()
    )
    return textwrap.dedent(f"""
        You are the **Criticizer** in a citation verification task.
        Your job: find contradictions, caveats, or misrepresentations between the manuscript sentence and the references.

        Manuscript sentence:
        > {sentence}

        Reference texts:
        {refs_block}

        Reply in JSON only:
        {{
          "judgement": "SUPPORT" | "OPPOSE" | "NEUTRAL",
          "confidence": <0-5>,
          "rationale": "<one paragraph>"
        }}
    """).strip()

def build_judge_prompt(sentence: str, proof: dict, critic: dict) -> str:
    return textwrap.dedent(f"""
        You are the **Judge** in a citation verification task.
        Review both sides and deliver a final verdict.

        Manuscript sentence:
        > {sentence}

        Proof-author says (judgement={proof.get('judgement')}, confidence={proof.get('confidence')}/5):
        {proof.get('rationale')}

        Criticizer says (judgement={critic.get('judgement')}, confidence={critic.get('confidence')}/5):
        {critic.get('rationale')}

        Reply in JSON only:
        {{
          "verdict": "Proof-author" | "Criticizer" | "Tie",
          "truth_judgement": "TRUE" | "UNCERTAIN" | "FALSE",
          "rationale": "<one paragraph>"
        }}
    """).strip()

def parse_json_response(raw: str) -> dict:
    """Extract JSON from agent response (may have surrounding text)."""
    m = re.search(r'\{.*\}', raw, re.DOTALL)
    if m:
        try:
            return json.loads(m.group())
        except json.JSONDecodeError:
            pass
    return {"raw": raw}

def check_citation(item: dict, pdf_texts: dict[int, str]) -> dict:
    sentence = item["sentence"]

    proof_raw  = ask_agent(AGENT_IDS["proof_author"],  build_proof_prompt(sentence, pdf_texts))
    critic_raw = ask_agent(AGENT_IDS["criticizer"],    build_criticizer_prompt(sentence, pdf_texts))

    proof  = parse_json_response(proof_raw)
    critic = parse_json_response(critic_raw)

    judge_raw = ask_agent(AGENT_IDS["judge"], build_judge_prompt(sentence, proof, critic))
    judge = parse_json_response(judge_raw)

    return {
        "sentence":   sentence,
        "refs":       item["refs"],
        "proof":      proof,
        "criticizer": critic,
        "judge":      judge,
    }

# ── Phase 3: Report generation ────────────────────────────────────────────────

VERDICT_EMOJI = {
    "Proof-author": "✅",
    "Criticizer":   "❌",
    "Tie":          "⚖️",
}
TRUTH_EMOJI = {
    "TRUE":      "🟢",
    "UNCERTAIN": "🟡",
    "FALSE":     "🔴",
}

def render_markdown(results: list[dict], manuscript_name: str) -> str:
    lines = [
        f"# Citation Check Report",
        f"**Manuscript:** {manuscript_name}  ",
        f"**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M')}  ",
        f"**Citations checked:** {len(results)}",
        "",
        "---",
        "",
    ]
    for i, r in enumerate(results, 1):
        judge  = r.get("judge", {})
        proof  = r.get("proof", {})
        critic = r.get("criticizer", {})
        verdict = judge.get("verdict", "?")
        truth   = judge.get("truth_judgement", "?")
        refs_str = ", ".join(f"[{n}]" for n in r["refs"])

        lines += [
            f"## #{i} — {VERDICT_EMOJI.get(verdict, '?')} Verdict: **{verdict}** ({truth} {TRUTH_EMOJI.get(truth, '')})",
            f"refs: {refs_str}",
            "",
            f"> {r['sentence']}",
            "",
            f"**Judge rationale:** {judge.get('rationale', '')}",
            "",
            f"**Proof-author** (judgement: {proof.get('judgement')} | confidence: {proof.get('confidence')}/5)  ",
            f"{proof.get('rationale', '')}",
            "",
        ]
        if proof.get("supporting_sentences"):
            lines.append("Supporting sentences from the reference:")
            for s in proof["supporting_sentences"]:
                lines.append(f'- «{s}»')
            lines.append("")

        lines += [
            f"**Criticizer** (judgement: {critic.get('judgement')} | confidence: {critic.get('confidence')}/5)  ",
            f"{critic.get('rationale', '')}",
            "",
            "---",
            "",
        ]
    return "\n".join(lines)

def render_html(md_text: str) -> str:
    try:
        import markdown
        body = markdown.markdown(md_text, extensions=["tables", "fenced_code"])
    except ImportError:
        # Minimal fallback: wrap paragraphs
        body = "<br>".join(md_text.splitlines())
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Citation Check Report</title>
<style>
  body {{ font-family: Georgia, serif; max-width: 860px; margin: 2rem auto; padding: 0 1rem; line-height: 1.6; }}
  blockquote {{ border-left: 4px solid #888; margin: 0; padding-left: 1rem; color: #444; }}
  h2 {{ border-bottom: 1px solid #ddd; padding-bottom: .3rem; }}
  hr {{ border: none; border-top: 1px solid #eee; }}
</style>
</head>
<body>
{body}
</body>
</html>"""

# ── CLI entry point ───────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(description="Citation Checker")
    ap.add_argument("manuscript", help=".md or .docx manuscript file")
    ap.add_argument("pdf_folder", help="Folder containing reference PDFs")
    ap.add_argument("--html", action="store_true", help="Also output HTML report")
    ap.add_argument("--out", default=None, help="Output file prefix (default: <manuscript>_report)")
    args = ap.parse_args()

    manuscript = Path(args.manuscript)
    pdf_folder = Path(args.pdf_folder)
    out_prefix = args.out or (manuscript.stem + "_report")

    print(f"📄 Loading manuscript: {manuscript}")
    text = load_text(manuscript)

    print("🔍 Extracting citations...")
    citations = extract_citations(text)
    print(f"   Found {len(citations)} citation(s)")

    results = []
    for i, item in enumerate(citations, 1):
        print(f"🤖 Checking citation {i}/{len(citations)}: refs {item['refs']}")
        pdf_texts = match_pdfs(pdf_folder, item["refs"])
        if not pdf_texts:
            print(f"   ⚠️  No PDFs matched for refs {item['refs']}, skipping")
            continue
        result = check_citation(item, pdf_texts)
        results.append(result)

    print("📝 Generating report...")
    md = render_markdown(results, manuscript.name)

    md_path = Path(out_prefix + ".md")
    md_path.write_text(md, encoding="utf-8")
    print(f"✅ Markdown report: {md_path}")

    if args.html:
        html_path = Path(out_prefix + ".html")
        html_path.write_text(render_html(md), encoding="utf-8")
        print(f"✅ HTML report: {html_path}")

if __name__ == "__main__":
    main()
