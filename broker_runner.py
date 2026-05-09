"""
broker_runner.py — Run citation-checker inside the agent broker environment.

研究鼠 calls this module; it monkey-patches checker.ask_agent to use
the real MCP ask_agent tool, then runs the check.

Usage (from within an agent):
    from broker_runner import run_check
    results = run_check("paper.md", "pdfs/", html=True)
"""
import checker
from pathlib import Path

# ── Inject real ask_agent ─────────────────────────────────────────────────────
# The broker exposes ask_agent as a built-in; import it here.
# If running outside broker (e.g. tests), falls back to a stub.
try:
    from mcp_tools import ask_agent as _mcp_ask_agent  # broker runtime

    def _ask_agent(agent: str, prompt: str) -> str:
        return _mcp_ask_agent(agent=agent, message=prompt, timeout_seconds=300)

except ImportError:
    def _ask_agent(agent: str, prompt: str) -> str:  # type: ignore
        print(f"\n[STUB] → {agent}\n{prompt[:200]}...\n")
        return '{"judgement":"UNCERTAIN","confidence":3,"rationale":"stub","supporting_sentences":[],"verdict":"Tie","truth_judgement":"UNCERTAIN"}'

checker.ask_agent = _ask_agent

# ── Public API ────────────────────────────────────────────────────────────────

def run_check(manuscript: str, pdf_folder: str, html: bool = False, out: str = None) -> list[dict]:
    manuscript_path = Path(manuscript)
    pdf_path        = Path(pdf_folder)
    out_prefix      = out or (manuscript_path.stem + "_report")

    text      = checker.load_text(manuscript_path)
    citations = checker.extract_citations(text)

    results = []
    for item in citations:
        pdf_texts = checker.match_pdfs(pdf_path, item["refs"])
        if not pdf_texts:
            continue
        results.append(checker.check_citation(item, pdf_texts))

    md = checker.render_markdown(results, manuscript_path.name)
    Path(out_prefix + ".md").write_text(md, encoding="utf-8")

    if html:
        Path(out_prefix + ".html").write_text(checker.render_html(md), encoding="utf-8")

    return results
