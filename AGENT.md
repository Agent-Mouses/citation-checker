# AGENT.md — Machine-readable context for AI agents

## What this repo does
Verifies citation accuracy in research manuscripts using a 3-agent debate pipeline.
Input: `.md` or `.docx` manuscript + folder of reference PDFs.
Output: Markdown (or HTML) report with per-citation verdicts.

## Entry points

### If you are 研究鼠 (or any agent inside the broker runtime)
```python
from broker_runner import run_check
results = run_check("paper.md", "pdfs/", html=False, out="report")
# Returns list[dict] — see Data Structures below
# Writes report.md (and report.html if html=True)
```

### If running as CLI (outside broker)
```bash
python checker.py <manuscript.md> <pdf_folder> [--html] [--out PREFIX]
```
Note: CLI requires `ask_agent` to be monkey-patched; use `broker_runner.py` instead.

## Agent roles (Phase 2)

| Variable key   | Agent  | Role         | Task                                      |
|----------------|--------|--------------|-------------------------------------------|
| `proof_author` | 鼠小弟 | Proof-author | Find supporting evidence; confidence 0–5  |
| `criticizer`   | 新聞鼠 | Criticizer   | Find contradictions/caveats; confidence 0–5 |
| `judge`        | 研究鼠 | Judge        | Final verdict based on both sides         |

Defined in `checker.py`:
```python
AGENT_IDS = {
    "proof_author": "鼠小弟",
    "criticizer":   "新聞鼠",
    "judge":        "研究鼠",
}
```

## Data structures

### Citation item (Phase 1 output)
```python
{
    "sentence": str,   # full sentence containing the citation
    "refs": [int],     # list of reference numbers, e.g. [12] or [3, 7]
}
```

### Check result (Phase 2+3 output, one per citation)
```python
{
    "sentence": str,
    "refs": [int],
    "proof": {
        "judgement": "TRUE" | "UNCERTAIN" | "FALSE",
        "confidence": int,          # 0–5
        "rationale": str,
        "supporting_sentences": [str],
    },
    "criticizer": {
        "judgement": "SUPPORT" | "OPPOSE" | "NEUTRAL",
        "confidence": int,          # 0–5
        "rationale": str,
    },
    "judge": {
        "verdict": "Proof-author" | "Criticizer" | "Tie",
        "truth_judgement": "TRUE" | "UNCERTAIN" | "FALSE",
        "rationale": str,
    },
}
```

## PDF matching rules
PDFs must be in the pdf folder. Matched by reference number using these patterns (in order):
1. `{N}.pdf`
2. `ref{N}.pdf`
3. `[{N}].pdf`
4. Any PDF whose filename contains `\b{N}\b`

If no PDF is found for a reference, that citation is skipped with a warning.

## File map
```
checker.py        — Phase 1 (extract), Phase 2 (agents), Phase 3 (report). Core logic.
broker_runner.py  — Injects real ask_agent MCP tool; public API for broker runtime.
requirements.txt  — pymupdf, python-docx, markdown
README.md         — Human-readable docs
AGENT.md          — This file
```

## How to extend
- **Change agent assignments**: edit `AGENT_IDS` in `checker.py`
- **Change citation pattern**: edit regex in `extract_citations()` in `checker.py`
- **Add output format**: add a `render_*()` function in `checker.py`, call it in `main()`
- **Change PDF extraction limit**: `max_chars` param in `extract_pdf_text()`

## Dependencies
```
pymupdf>=1.24.0     # PDF text extraction (fitz)
python-docx>=1.1.0  # .docx input support
markdown>=3.6       # HTML report rendering (optional, has fallback)
```
Install: `pip install -r requirements.txt`
