#!/usr/bin/env python3
"""
broker_runner.py — Run citation-checker inside the agent broker environment.

Usage:
  python3 broker_runner.py prepare <manuscript> <pdf_folder> [--work-dir /tmp/citation-check] [--ref-map refs.json] [--debug]
  python3 broker_runner.py report  <work_dir> [--html]
  python3 broker_runner.py run     <manuscript> <pdf_folder> [--html] [--out PREFIX] [--ask-agent-script path] [--ref-map refs.json] [--debug]
"""
import sys, json, argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import checker

CACHE_DIR = Path("/tmp/citation_cache")


def _local_judge(prompt: str) -> str:
    """Local judge logic: compare proof vs criticizer confidence to decide verdict."""
    import re
    proof_conf = re.search(r"Proof-author says \(judgement=(\w+), confidence=(\d+)", prompt)
    critic_conf = re.search(r"Criticizer says \(judgement=(\w+), confidence=(\d+)", prompt)
    p_j = proof_conf.group(1) if proof_conf else "UNCERTAIN"
    p_c = int(proof_conf.group(2)) if proof_conf else 3
    c_j = critic_conf.group(1) if critic_conf else "NEUTRAL"
    c_c = int(critic_conf.group(2)) if critic_conf else 3

    if p_j == "TRUE" and c_j in ("SUPPORT", "NEUTRAL") and p_c >= c_c:
        verdict, truth = "Proof-author", "TRUE"
    elif c_j == "OPPOSE" and c_c > p_c:
        verdict, truth = "Criticizer", "FALSE"
    elif p_j == "TRUE" and p_c > c_c:
        verdict, truth = "Proof-author", "TRUE"
    else:
        verdict, truth = "Tie", "UNCERTAIN"

    rationale = f"Proof-author ({p_j}, conf {p_c}) vs Criticizer ({c_j}, conf {c_c}). Verdict: {verdict}."
    return json.dumps({"verdict": verdict, "truth_judgement": truth, "rationale": rationale})


def _cache_pdf_text(key: str, text: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    p = CACHE_DIR / f"{key}.txt"
    p.write_text(text, encoding="utf-8")
    return p


def _build_slim_proof_prompt(sentence: str, cache_paths: dict) -> str:
    paths_block = "\n".join(f"[{k}]: {v}" for k, v in cache_paths.items())
    return (
        f"Verify citation sentence:\n> {sentence}\n\n"
        f"PDF text files:\n{paths_block}\n\n"
        "Reply JSON: {\"judgement\":\"TRUE|UNCERTAIN|FALSE\","
        "\"confidence\":0-5,\"rationale\":\"...\",\"supporting_sentences\":[]}"
    )


def _build_slim_criticizer_prompt(sentence: str, cache_paths: dict) -> str:
    paths_block = "\n".join(f"[{k}]: {v}" for k, v in cache_paths.items())
    return (
        f"Find contradictions for citation sentence:\n> {sentence}\n\n"
        f"PDF text files:\n{paths_block}\n\n"
        "Reply JSON: {\"judgement\":\"SUPPORT|OPPOSE|NEUTRAL\","
        "\"confidence\":0-5,\"rationale\":\"...\"}"
    )


def _prepare_cache(pdf_texts: dict) -> dict[str, str]:
    """Store pdf_texts to cache files; return {ref_key: cache_path_str}."""
    cache_paths: dict[str, str] = {}
    for ref, text in pdf_texts.items():
        key = str(ref).replace("/", "_").replace(" ", "_")
        p = _cache_pdf_text(key, text)
        cache_paths[ref] = str(p)
    return cache_paths


def cmd_prepare(args):
    manuscript = Path(args.manuscript)
    pdf_folder = Path(args.pdf_folder)
    work_dir = Path(args.work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "responses").mkdir(exist_ok=True)

    ref_map: dict | None = None
    if args.ref_map:
        ref_map = json.loads(Path(args.ref_map).read_text())

    text = checker.load_text(manuscript)
    citations = checker.extract_citations(text)

    tasks = []
    for i, item in enumerate(citations):
        pdf_texts = checker.match_pdfs(
            pdf_folder, item["refs"], ref_map=ref_map, debug=args.debug
        )
        if not pdf_texts:
            continue
        cache_paths = _prepare_cache(pdf_texts)
        task = {
            "id": i,
            "sentence": item["sentence"],
            "refs": item["refs"],
            "ref_style": item.get("ref_style", "numeric"),
            "has_pdf": bool(pdf_texts),
            "prompts": {
                "proof_author": {
                    "agent": "鼠小弟",
                    "message": _build_slim_proof_prompt(item["sentence"], cache_paths),
                },
                "criticizer": {
                    "agent": "新聞鼠",
                    "message": _build_slim_criticizer_prompt(item["sentence"], cache_paths),
                },
            },
        }
        tasks.append(task)

    manifest = {
        "manuscript": str(manuscript),
        "total_citations": len(citations),
        "tasks": tasks,
    }
    (work_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2)
    )
    print(json.dumps({"status": "prepared", "work_dir": str(work_dir), "task_count": len(tasks)}))


def cmd_report(args):
    work_dir = Path(args.work_dir)
    manifest = json.loads((work_dir / "manifest.json").read_text())
    responses_dir = work_dir / "responses"

    results = []
    for task in manifest["tasks"]:
        tid = task["id"]
        resp_file = responses_dir / f"{tid}.json"
        if not resp_file.exists():
            continue
        resp = json.loads(resp_file.read_text())

        proof = checker.parse_json_response(resp.get("proof_author", "{}"))
        critic = checker.parse_json_response(resp.get("criticizer", "{}"))

        judge_prompt = checker.build_judge_prompt(task["sentence"], proof, critic)
        judge_resp = resp.get("judge")
        if judge_resp:
            judge = checker.parse_json_response(judge_resp)
        else:
            print(json.dumps({
                "status": "need_judge",
                "task_id": tid,
                "agent": "研究鼠",
                "message": judge_prompt,
            }))
            continue

        results.append({
            "sentence":   task["sentence"],
            "refs":       task["refs"],
            "ref_style":  task.get("ref_style", "numeric"),
            "proof":      proof,
            "criticizer": critic,
            "judge":      judge,
        })

    if results:
        md = checker.render_markdown(results, Path(manifest["manuscript"]).name)
        out_prefix = str(work_dir / "report")
        Path(out_prefix + ".md").write_text(md, encoding="utf-8")
        if args.html:
            Path(out_prefix + ".html").write_text(checker.render_html(md), encoding="utf-8")
        print(json.dumps({
            "status": "done",
            "report": out_prefix + ".md",
            "citations_checked": len(results),
        }))


def cmd_run(args):
    manuscript = Path(args.manuscript)
    pdf_folder = Path(args.pdf_folder)

    ref_map: dict | None = None
    if args.ref_map:
        ref_map = json.loads(Path(args.ref_map).read_text())

    if args.ask_agent_script:
        import subprocess
        script = Path(args.ask_agent_script)

        def _ask(agent, prompt):
            if agent == "研究鼠":
                # Judge is self — produce a local deterministic verdict
                return _local_judge(prompt)
            r = subprocess.run(
                [sys.executable, str(script), agent, prompt],
                capture_output=True, text=True, timeout=600
            )
            return r.stdout.strip()
        checker.ask_agent = _ask
    else:
        def _stub(agent, prompt):
            return '{"judgement":"UNCERTAIN","confidence":3,"rationale":"stub response","supporting_sentences":[],"verdict":"Tie","truth_judgement":"UNCERTAIN"}'
        checker.ask_agent = _stub

    text = checker.load_text(manuscript)
    citations = checker.extract_citations(text)

    results = []
    for item in citations:
        pdf_texts = checker.match_pdfs(
            pdf_folder, item["refs"], ref_map=ref_map, debug=args.debug
        )
        if not pdf_texts:
            continue
        # Cache PDF texts so slim prompts can reference them
        _prepare_cache(pdf_texts)
        results.append(checker.check_citation(item, pdf_texts))

    out_prefix = args.out or (manuscript.stem + "_report")
    md = checker.render_markdown(results, manuscript.name)
    Path(out_prefix + ".md").write_text(md, encoding="utf-8")
    if args.html:
        Path(out_prefix + ".html").write_text(checker.render_html(md), encoding="utf-8")

    print(json.dumps({"status": "done", "report": out_prefix + ".md", "citations_checked": len(results)}))
    return results


def main():
    ap = argparse.ArgumentParser(description="Citation Checker Broker Runner")
    sub = ap.add_subparsers(dest="cmd")

    p_prep = sub.add_parser("prepare")
    p_prep.add_argument("manuscript")
    p_prep.add_argument("pdf_folder")
    p_prep.add_argument("--work-dir", default="/tmp/citation-check")
    p_prep.add_argument("--ref-map", default=None)
    p_prep.add_argument("--debug", action="store_true")

    p_report = sub.add_parser("report")
    p_report.add_argument("work_dir")
    p_report.add_argument("--html", action="store_true")

    p_run = sub.add_parser("run")
    p_run.add_argument("manuscript")
    p_run.add_argument("pdf_folder")
    p_run.add_argument("--html", action="store_true")
    p_run.add_argument("--out", default=None)
    p_run.add_argument("--ask-agent-script", default=None)
    p_run.add_argument("--ref-map", default=None)
    p_run.add_argument("--debug", action="store_true")

    args = ap.parse_args()
    if args.cmd == "prepare":
        cmd_prepare(args)
    elif args.cmd == "report":
        cmd_report(args)
    elif args.cmd == "run":
        cmd_run(args)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
