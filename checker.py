#!/usr/bin/env python3
"""
Citation Checker — 論文引用自動校對工具
Usage: python checker.py <manuscript.md> <pdf_folder> [--html] [--debug] [--ref-map refs.json]
"""
import re, sys, json, argparse, textwrap
from pathlib import Path
from datetime import datetime

# ── Regex patterns ────────────────────────────────────────────────────────────

_AY_PAREN = re.compile(
    r'\('
    r'('
    r'[A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?(?:\s*[&,]\s*[A-Z][A-Za-z\-]+)*,\s*\d{4}'
    r'(?:\s*;\s*[A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?(?:\s*[&,]\s*[A-Z][A-Za-z\-]+)*,\s*\d{4})*'
    r')'
    r'\)'
)

_AY_INLINE = re.compile(
    r'([A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?'
    r'(?:\s*[&,]\s*[A-Z][A-Za-z\-]+)*)'
    r'\s*\((\d{4})\)'
)

# ── Phase 1: Extract citations ────────────────────────────────────────────────

def load_text(path: Path) -> str:
    if path.suffix == ".docx":
        import docx
        return "\n".join(p.text for p in docx.Document(path).paragraphs)
    return path.read_text(encoding="utf-8")


def detect_ref_style(text: str) -> str:
    numeric = len(re.findall(r'\[\d+\]', text))
    ay = len(_AY_PAREN.findall(text)) + len(_AY_INLINE.findall(text))
    if ay > numeric:
        return "author_year"
    if numeric > 0:
        return "numeric"
    return "unknown"


def _normalize_ay_key(author_part: str, year: str) -> str:
    first = re.split(r'\s+et\s+al', author_part, flags=re.I)[0]
    first = re.split(r'[&,]', first)[0].strip()
    return f"{first}_{year}"


def _extract_ay_refs(sentence: str) -> list[str]:
    keys: list[str] = []
    for match in _AY_PAREN.finditer(sentence):
        inner = match.group(1)
        for entry in re.split(r'\s*;\s*', inner):
            m = re.match(
                r'([A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?(?:\s*[&,]\s*[A-Z][A-Za-z\-]+)*)'
                r',\s*(\d{4})',
                entry.strip()
            )
            if m:
                keys.append(_normalize_ay_key(m.group(1), m.group(2)))
    for m in _AY_INLINE.finditer(sentence):
        keys.append(_normalize_ay_key(m.group(1), m.group(2)))
    return keys


def extract_citations(text: str) -> list[dict]:
    sentences = re.split(r'(?<=[.!?])\s+', text)
    results = []
    for sent in sentences:
        numeric_refs: list[int] = []
        for r in re.findall(r'\[(\d+(?:,\s*\d+)*)\]', sent):
            numeric_refs.extend(int(x.strip()) for x in r.split(","))

        ay_refs = _extract_ay_refs(sent)

        if not numeric_refs and not ay_refs:
            continue

        refs: list = sorted(set(numeric_refs)) + ay_refs
        if numeric_refs and ay_refs:
            ref_style = "mixed"
        elif ay_refs:
            ref_style = "author_year"
        else:
            ref_style = "numeric"

        results.append({"sentence": sent.strip(), "refs": refs, "ref_style": ref_style})
    return results


def _match_ay_pdf(
    pdf_folder: Path, key: str, debug: bool = False
) -> Path | None:
    author, year = key.rsplit("_", 1)
    pdfs = list(pdf_folder.glob("*.pdf"))
    if debug:
        print(f"[DEBUG] matching key={key}, folder={pdf_folder}", file=sys.stderr)
    exact = pdf_folder / f"{key}.pdf"
    if exact.exists():
        if debug:
            print(f"[DEBUG] exact match: {exact}", file=sys.stderr)
        return exact
    for p in pdfs:
        if p.stem.lower() == key.lower():
            if debug:
                print(f"[DEBUG] case-insensitive match: {p}", file=sys.stderr)
            return p
    for p in pdfs:
        stem = p.stem.lower()
        if year in stem and author.lower() in stem:
            if debug:
                print(f"[DEBUG] fuzzy match: {p}", file=sys.stderr)
            return p
    if debug:
        print(f"[DEBUG] no match for key={key}", file=sys.stderr)
    return None


def match_pdfs(
    pdf_folder: Path,
    refs: list,
    ref_map: dict[str, str] | None = None,
    debug: bool = False,
) -> dict:
    pdfs = list(pdf_folder.glob("*.pdf"))
    matched: dict = {}
    for ref in refs:
        if isinstance(ref, int):
            candidates = [
                pdf_folder / f"{ref}.pdf",
                pdf_folder / f"ref{ref}.pdf",
                pdf_folder / f"[{ref}].pdf",
            ]
            found = next((p for p in candidates if p.exists()), None)
            if not found:
                found = next((p for p in pdfs if re.search(rf'\b{ref}\b', p.stem)), None)
            if found:
                matched[ref] = extract_pdf_text(found)
        else:
            # author-year key
            pdf_path: Path | None = None
            if ref_map and ref in ref_map:
                candidate = pdf_folder / ref_map[ref]
                if candidate.exists():
                    pdf_path = candidate
                    if debug:
                        print(f"[DEBUG] ref_map hit: {ref} → {candidate}", file=sys.stderr)
            if pdf_path is None:
                pdf_path = _match_ay_pdf(pdf_folder, ref, debug=debug)
            if pdf_path:
                matched[ref] = extract_pdf_text(pdf_path)
    return matched


def extract_pdf_text(pdf_path: Path, max_chars: int = 8000) -> str:
    try:
        import fitz
        doc = fitz.open(str(pdf_path))
        text = "".join(page.get_text() for page in doc)
        return text[:max_chars]
    except Exception as e:
        return f"[PDF read error: {e}]"


def parse_references(text: str) -> dict[str, str]:
    m = re.search(r'\n#{1,3}\s*(?:References|Bibliography)\s*\n', text, re.I)
    if not m:
        return {}
    ref_block = text[m.end():]
    entries: dict[str, str] = {}
    for line in ref_block.splitlines():
        line = line.strip()
        if not line:
            continue
        m2 = re.match(r'([A-Z][A-Za-z\-]+).*?\((\d{4})\)', line)
        if m2:
            key = f"{m2.group(1)}_{m2.group(2)}"
            entries[key] = line
    return entries

# ── Phase 2: Multi-agent debate ───────────────────────────────────────────────

AGENT_IDS = {
    "proof_author": "鼠小弟",
    "criticizer":   "新聞鼠",
    "judge":        "研究鼠",
}


def ask_agent(agent: str, prompt: str) -> str:
    raise NotImplementedError("ask_agent must be injected by the broker runtime")


def _refs_display(refs: list) -> str:
    parts = []
    for r in refs:
        parts.append(f"[{r}]" if isinstance(r, int) else f"({r})")
    return ", ".join(parts)


def build_proof_prompt(sentence: str, pdf_texts: dict) -> str:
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


def build_criticizer_prompt(sentence: str, pdf_texts: dict) -> str:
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
    m = re.search(r'\{.*\}', raw, re.DOTALL)
    if m:
        try:
            return json.loads(m.group())
        except json.JSONDecodeError:
            pass
    return {"raw": raw}


def check_citation(item: dict, pdf_texts: dict) -> dict:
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
        "ref_style":  item.get("ref_style", "numeric"),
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
        refs_str = _refs_display(r["refs"])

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
    ap.add_argument("--debug", action="store_true", help="Print PDF matching debug info to stderr")
    ap.add_argument("--ref-map", default=None, help="JSON file mapping author-year keys to PDF filenames")
    args = ap.parse_args()

    manuscript = Path(args.manuscript)
    pdf_folder = Path(args.pdf_folder)
    out_prefix = args.out or (manuscript.stem + "_report")

    ref_map: dict[str, str] | None = None
    if args.ref_map:
        ref_map = json.loads(Path(args.ref_map).read_text())

    print(f"📄 Loading manuscript: {manuscript}")
    text = load_text(manuscript)

    style = detect_ref_style(text)
    print(f"   Detected ref style: {style}")

    print("🔍 Extracting citations...")
    citations = extract_citations(text)
    print(f"   Found {len(citations)} citation(s)")

    results = []
    for i, item in enumerate(citations, 1):
        print(f"🤖 Checking citation {i}/{len(citations)}: refs {item['refs']}")
        pdf_texts = match_pdfs(pdf_folder, item["refs"], ref_map=ref_map, debug=args.debug)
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
