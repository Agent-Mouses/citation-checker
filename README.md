# citation-checker

論文引用自動校對工具，使用 AI 多代理人協作流程驗證每一條引用的正確性。

## 架構

```
manuscript (.md/.docx)  +  reference PDFs
         │
         ▼
   Phase 1: Extract citations
   ─ find every sentence with [N] markers
   ─ match reference numbers → PDF files
         │
         ▼
   Phase 2: Multi-agent debate (per citation)
   ┌─────────────────────────────────────────┐
   │  鼠小弟  → Proof-author  (find support) │
   │  新聞鼠  → Criticizer    (find flaws)   │
   │  研究鼠  → Judge         (final verdict)│
   └─────────────────────────────────────────┘
         │
         ▼
   Phase 3: Markdown / HTML report
```

Each agent runs independently with its own session — no shared history.

## Usage

### CLI (standalone, requires `ask_agent` stub)

```bash
pip install -r requirements.txt
python checker.py paper.md pdfs/ --html
```

### Inside agent broker (研究鼠 calls this)

```python
from broker_runner import run_check
results = run_check("paper.md", "pdfs/", html=True)
```

## PDF naming convention

Place reference PDFs in the pdf folder named by reference number:

```
pdfs/
  1.pdf
  2.pdf
  12.pdf
  ...
```

Also accepts: `ref12.pdf`, `[12].pdf`, or any filename containing the number.

## Output example

```markdown
## #22 — ✅ Verdict: Proof-author (TRUE 🟢)
refs: [12]

> Similarly, for the composite outcome...

**Judge rationale:** The Canadian OR is directly supported...

**Proof-author** (judgement: TRUE | confidence: 5/5)
The Canadian study directly reports a weighted OR of 0.56...

**Criticizer** (judgement: OPPOSE | confidence: 2/5)
Reference 12 reports the stated Canadian OR, but it cautions...
```

## Agents

| Role | Agent | Task |
|------|-------|------|
| Proof-author | 鼠小弟 | Find supporting evidence, confidence 0–5 |
| Criticizer | 新聞鼠 | Find contradictions/caveats, confidence 0–5 |
| Judge | 研究鼠 | Final verdict: Proof-author / Criticizer / Tie |
