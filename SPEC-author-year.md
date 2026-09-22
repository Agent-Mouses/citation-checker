# Spec: Author-Year Citation Support

**Status:** Draft  
**Date:** 2026-05-10  
**Scope:** `checker.py` — `extract_citations()` + `match_pdfs()`

---

## 1. 需要改哪些函式

| 函式 | 改動 |
|------|------|
| `extract_citations(text)` | 新增 author-year regex；回傳的 `refs` 從 `list[int]` 改為 `list[str \| int]` |
| `match_pdfs(pdf_folder, refs)` | 參數型別從 `list[int]` 改為 `list[str \| int]`；新增 author-year → PDF 的對應邏輯 |
| `check_citation()` / `render_markdown()` | `refs` 顯示格式需相容字串 key（現有邏輯不需大改） |
| *(新增)* `parse_references(text)` | 從文末 References 段落建立 `author-year key → PDF filename` 的 mapping |

---

## 2. Author-Year Regex Patterns

### 2.1 Pattern 定義

```python
# 括號內引用：(Smith et al., 2020) / (Smith & Jones, 2019) / (WHO, 2023)
# 支援分號分隔多筆：(Smith, 2020; Jones, 2021)
_AY_PAREN = re.compile(
    r'\(('
    r'(?:[A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?'   # 第一作者（含 et al.）
    r'(?:\s*[&,]\s*[A-Z][A-Za-z\-]+)*'          # 可選第二作者（& 或 ,）
    r',\s*\d{4}'                                  # 年份
    r'(?:\s*;\s*'                                 # 分號分隔多筆
    r'[A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?'
    r'(?:\s*[&,]\s*[A-Z][A-Za-z\-]+)*'
    r',\s*\d{4})*'
    r')\)'
)

# 行文中引用：Smith et al. (2020)
_AY_INLINE = re.compile(
    r'([A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?'
    r'(?:\s*[&,]\s*[A-Z][A-Za-z\-]+)*)'
    r'\s*\((\d{4})\)'
)
```

### 2.2 Key 正規化

從 match 結果提取統一 key，格式為 `"Author_YYYY"`：

```python
def _normalize_ay_key(author_part: str, year: str) -> str:
    # 取第一作者姓氏，移除 et al.
    first = re.split(r'\s+et\s+al', author_part, flags=re.I)[0]
    first = re.split(r'[&,]', first)[0].strip()
    return f"{first}_{year}"
# 範例：
# "Smith et al., 2020"  → "Smith_2020"
# "Smith & Jones, 2019" → "Smith_2019"
# "WHO, 2023"           → "WHO_2023"
```

### 2.3 `extract_citations()` 回傳格式變更

```python
# 舊格式
{"sentence": "...", "refs": [1, 2]}

# 新格式（向後相容）
{"sentence": "...", "refs": [1, 2],          "ref_style": "numeric"}
{"sentence": "...", "refs": ["Smith_2020"],   "ref_style": "author_year"}
{"sentence": "...", "refs": [1, "WHO_2023"],  "ref_style": "mixed"}   # 混用時
```

---

## 3. PDF 命名與對應方式

### 3.1 命名慣例（建議）

```
pdfs/
  Smith_2020.pdf
  SmithJones_2019.pdf
  WHO_2023.pdf
  1.pdf                  # 數字格式繼續支援
```

### 3.2 `match_pdfs()` 對應邏輯

author-year key 的查找順序：

1. **精確檔名**：`{key}.pdf`（e.g. `Smith_2020.pdf`）
2. **大小寫不敏感**：`smith_2020.pdf`
3. **年份 + 作者模糊比對**：PDF stem 同時包含年份數字 AND 第一作者姓氏（不分大小寫）
4. **找不到**：回傳 `None`，在報告中標記 `⚠️ PDF not found`

```python
def _match_ay_pdf(pdf_folder: Path, key: str) -> Path | None:
    author, year = key.rsplit("_", 1)
    pdfs = list(pdf_folder.glob("*.pdf"))
    # 1. exact
    exact = pdf_folder / f"{key}.pdf"
    if exact.exists():
        return exact
    # 2. case-insensitive exact
    for p in pdfs:
        if p.stem.lower() == key.lower():
            return p
    # 3. fuzzy: stem contains both author and year
    for p in pdfs:
        stem = p.stem.lower()
        if year in stem and author.lower() in stem:
            return p
    return None
```

---

## 4. Reference List 解析（`parse_references()`）

### 4.1 是否需要？

**需要**，原因：
- 使用者的 PDF 可能用任意檔名（e.g. `paper_downloaded_final.pdf`）
- Reference list 可提供 `author-year key → 完整書目` 的 mapping，再由使用者或工具對應到 PDF

### 4.2 解析邏輯

```python
def parse_references(text: str) -> dict[str, str]:
    """
    從文末 References / Bibliography 段落提取 author-year → 完整書目字串。
    回傳 {"Smith_2020": "Smith, J. et al. (2020). Title. Journal...", ...}
    """
    # 找 References 段落起點
    m = re.search(r'\n#{1,3}\s*(?:References|Bibliography)\s*\n', text, re.I)
    if not m:
        return {}
    ref_block = text[m.end():]
    
    entries = {}
    # 常見格式：Smith, J., & Jones, K. (2020). Title...
    for line in ref_block.splitlines():
        line = line.strip()
        if not line:
            continue
        m2 = re.match(r'([A-Z][A-Za-z\-]+).*?\((\d{4})\)', line)
        if m2:
            key = f"{m2.group(1)}_{m2.group(2)}"
            entries[key] = line
    return entries
```

### 4.3 整合到主流程

```python
# main() 中
ref_map = parse_references(text)   # key → 書目字串
# match_pdfs() 可接受 ref_map 作為 hint，讓使用者事先建立 key→filename 的 JSON 對應表
```

### 4.4 可選：外部 mapping 檔

支援 `--ref-map refs.json` 參數，格式：

```json
{
  "Smith_2020": "smith2020_downloaded.pdf",
  "WHO_2023":   "who_report_2023.pdf"
}
```

這讓使用者可以手動指定任意檔名，不依賴命名慣例。

---

## 5. 向後相容

| 項目 | 保證 |
|------|------|
| `[N]` 格式 | 完全不動，regex 獨立 |
| `refs: list[int]` | 數字引用時仍為 `list[int]` |
| `match_pdfs(folder, [1,2,3])` | 傳入純整數 list 行為不變 |
| CLI 參數 | 不新增必填參數；`--ref-map` 為可選 |
| 報告格式 | `[N]` 顯示不變；author-year 顯示為 `(Smith_2020)` |

---

## 6. 實作順序建議

```
1. _normalize_ay_key()          — 純函式，先寫測試
2. extract_citations() 擴充     — 加 author-year regex，合併結果
3. _match_ay_pdf()              — 獨立函式，不影響數字路徑
4. match_pdfs() 擴充            — 依 ref 型別分派到數字或 AY 路徑
5. parse_references()           — 可選，最後加
6. --ref-map CLI 參數           — 可選，最後加
```

---

## 7. 測試案例

```python
# extract_citations 應能抓到：
text = """
Mortality rates increased significantly (Smith et al., 2020).
This was confirmed by Smith & Jones (2019) in a meta-analysis.
Multiple studies agree (WHO, 2023; Jones, 2021).
Numeric citations still work [1, 2].
"""
# 預期 refs:
# ["Smith_2020"]
# ["Smith_2019"]
# ["WHO_2023", "Jones_2021"]
# [1, 2]
```

---

## 8. 已知問題與修正

### 8.1 ask_agent 800 字元限制 vs PDF 全文 🔧 最大 Blocker

**問題**：Phase 2 的 debate prompt 含完整 PDF 文字（8000+ chars），遠超 ask_agent 800 char 上限，導致訊息被截斷或拒送。

**選項評估**：

| 選項 | 說明 | 優點 | 缺點 | 改動幅度 |
|------|------|------|------|----------|
| A | checker 用 pymupdf 提取引用句周圍段落（≤600 chars） | 精準；只送相關文字 | 需要 pymupdf 依賴；段落切割邏輯需維護；可能切到不完整段落 | 中 |
| B | 研究鼠自己跑所有角色（Proof-author / Criticizer / Judge），不透過 ask_agent | 不受字元限制；單一 agent 控制全流程 | 架構大改；失去多 agent 交叉驗證的意義；研究鼠 prompt 複雜度暴增 | 大 |
| C | PDF 全文存為本地 `.txt`，ask_agent 只傳引用句 + 檔案路徑 | 改動最小；payload < 200 chars；保留多 agent 架構 | 研究鼠需有讀檔工具（shell/read）；路徑必須在容器內可存取 | 小 |

**🔧 推薦：選項 C（主方案）+ 選項 A 作為 fallback**

理由：
- C 改動最小，不破壞現有 ask_agent 介面與多 agent 架構
- 研究鼠已有 `shell` 工具可讀本地檔案，路徑可存取
- 若研究鼠讀檔失敗（工具限制），自動退回 A：用 pymupdf 提取引用句前後 ±3 段（約 500 chars）

**選項 C 實作方式**：

```python
# checker.py — prepare 階段
import tempfile, pathlib

_CACHE_DIR = pathlib.Path(tempfile.gettempdir()) / "citation_cache"
_CACHE_DIR.mkdir(exist_ok=True)

def _cache_pdf_text(key: str, text: str) -> pathlib.Path:
    p = _CACHE_DIR / f"{key}.txt"
    p.write_text(text, encoding="utf-8")
    return p

# Phase 2 prompt 改為（< 200 chars）：
DEBATE_PROMPT_TEMPLATE = """\
驗證引用句：「{sentence}」
參考文獻 [{ref}] 全文路徑：{txt_path}
請先讀取檔案，再判斷引用是否準確。
"""
```

**選項 A fallback（pymupdf 段落提取）**：

```python
def _extract_context(pdf_path: Path, sentence: str, max_chars: int = 500) -> str:
    """提取引用句在 PDF 中最相關的段落，控制在 max_chars 以內。"""
    import fitz  # pymupdf
    doc = fitz.open(pdf_path)
    full = " ".join(page.get_text() for page in doc)
    # 找最相似的 500-char 視窗（簡單：找關鍵詞位置）
    keywords = sentence.split()[:5]  # 取前 5 個詞
    best_pos = 0
    for kw in keywords:
        pos = full.lower().find(kw.lower())
        if pos > 0:
            best_pos = pos
            break
    start = max(0, best_pos - 200)
    return full[start : start + max_chars]
```

**決策流程**：

```
prepare() 時：
  1. 嘗試將 PDF 全文寫入 /tmp/citation_cache/{key}.txt
  2. manifest entry 記錄 txt_path
  3. Phase 2 prompt 用 DEBATE_PROMPT_TEMPLATE（路徑版）

若研究鼠回報「無法讀取檔案」：
  → 自動切換：用 _extract_context() 提取 500-char 段落嵌入 prompt
```

---

### 8.2 manifest `has_pdf` 欄位不準

**問題**：prepare 階段輸出 `has_pdf: False`，但 PDF 文字已嵌入 prompt（或已寫入 cache txt）。欄位語意不清。

**修正**：拆成兩個欄位，語意明確：

```python
# checker.py — 建立 manifest entry 時
entry["pdf_file_found"] = pdf_path is not None        # PDF 檔案是否存在
entry["pdf_text_available"] = bool(pdf_text)          # 文字是否可用（含 cache）
# 舊的 has_pdf 欄位移除，避免混淆
```

manifest 輸出範例：
```json
{
  "ref": "Smith_2020",
  "sentence": "Mortality rates increased...",
  "pdf_file_found": true,
  "pdf_text_available": true,
  "txt_cache_path": "/tmp/citation_cache/Smith_2020.txt"
}
```

---

### 8.3 author-year → numbered 格式自動轉換

**問題**：實際論文用 author-year 格式，但 checker 內部邏輯（Phase 2 debate、報告輸出）預設 numbered。使用者需手動轉換，體驗差。

**修正**：`extract_citations()` 同時跑兩組 regex，自動偵測並統一處理，不需 CLI flag。

```python
def detect_ref_style(text: str) -> str:
    numeric = len(re.findall(r'\[\d+\]', text))
    ay = len(_AY_PAREN.findall(text)) + len(_AY_INLINE.findall(text))
    if ay > numeric * 2:   # AY 明顯多於 numeric 才判定為 AY
        return "author_year"
    if numeric > 0:
        return "numeric"
    return "unknown"
```

**內部轉換**：checker 在 prepare 階段建立 `ay_key → sequential_int` 的 mapping，讓 Phase 2 debate 統一用數字 ref，報告輸出時再還原為 author-year 顯示。

```python
# prepare() 中
if ref_style == "author_year":
    ay_to_num = {key: i+1 for i, key in enumerate(sorted(all_ay_keys))}
    num_to_ay = {v: k for k, v in ay_to_num.items()}
    # manifest 記錄 mapping，報告輸出時用 num_to_ay 還原
```

這樣 Phase 2 的 prompt 可以用 `[1]`、`[2]` 等短格式，不影響 800 char 限制。

---

### 8.4 PDF 匹配失敗 — 加 debug/verbose 模式

**問題**：即使 PDF 命名正確（如 `9.pdf`），checker 有時仍報告找不到。失敗時無法得知原因（檔名不符？路徑錯誤？文字提取失敗？）。

**修正**：加 `--debug` flag，每步匹配過程輸出到 stderr。

```python
def _match_pdf(pdf_folder: Path, ref: str | int, debug: bool = False) -> Path | None:
    candidates = list(pdf_folder.glob("*.pdf"))
    if debug:
        print(f"[DEBUG] ref={ref!r}, folder={pdf_folder}, found {len(candidates)} PDFs: {[p.name for p in candidates]}", file=sys.stderr)
    
    if isinstance(ref, int):
        exact = pdf_folder / f"{ref}.pdf"
        if debug:
            print(f"[DEBUG] trying exact: {exact} → {'✓' if exact.exists() else '✗'}", file=sys.stderr)
        return exact if exact.exists() else None
    
    # author-year 路徑
    for step, p in enumerate(_ay_candidates(pdf_folder, ref)):
        if debug:
            print(f"[DEBUG] step {step+1}: trying {p.name} → {'✓' if p.exists() else '✗'}", file=sys.stderr)
        if p.exists():
            return p
    return None
```

CLI 加 `--debug` flag：
```
python -m citation_checker paper.md pdfs/ --debug
```

debug 輸出只寫 stderr，不污染 stdout 的 JSON/Markdown 報告。
