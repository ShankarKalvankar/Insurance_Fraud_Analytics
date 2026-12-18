"""One investigation with a real LLM provider, next to the mock run of the same claim.

    python backend/scripts/real_llm_check.py [--claim DEMO-CLM-011549] [--provider anthropic|openai|ollama]
        [--text-model NAME] [--vision-model NAME] [--doc-reader stored|tesseract|vision] [--model NAME]

The provider and key come from .env (LLM_PROVIDER / ANTHROPIC_API_KEY / OPENAI_API_KEY / OLLAMA_BASE_URL) unless
--provider is given. Models and the document reader are per step: TEXT_MODEL (investigate, report), VISION_MODEL (only
with DOC_READER=vision) and DOC_READER (stored | tesseract | vision, default stored: no image goes to any model);
LLM_MODEL (--model) is the fallback for both models. Each flag overrides the matching .env value. The output shows
the model and the document reader used by every step. Both runs use an in-memory checkpointer and nothing is written to the app database, so the demo
state stays clean. The run pauses at the human-approval step like any other; this script approves it with a fixed
comment so the report gets written. Prints: the node-by-node trace, latency, tokens, schema failures, what was sent to
the vision step, the verdict, and the report, then a side-by-side comparison with the mock. Full text goes to
var/llm_check/<label>.md. Exit codes: 0 ok, 2 provider not usable (no key / server not reachable).
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def use_provider(provider: str, model: str | None, **extra: str | None):
    """Set the provider (and optional per-step overrides) for this process, then reload the settings."""
    from app.config import get_settings

    os.environ["LLM_PROVIDER"] = provider
    if model:
        os.environ["LLM_MODEL"] = model
    for key, value in extra.items():  # text_model, vision_model, doc_reader
        if value:
            os.environ[key.upper()] = value
    get_settings.cache_clear()
    return get_settings()


def step_models(s, llm, vision) -> dict[str, str]:
    """What each step uses: the model name, and for doc_check the reader (stored = no model, nothing sent)."""
    if s.llm_provider.lower() == "mock":
        return {"doc_check": "reader=stored (mock)", "investigate": "mock", "report": "mock"}
    mode = s.doc_reader_mode
    doc = {
        "stored": "reader=stored (no model, no image sent)",
        "vision": f"reader=vision model={getattr(vision or llm, 'name', '?')}",
        "tesseract": f"reader=tesseract text model={llm.name}",
    }[mode]
    return {"doc_check": doc, "investigate": f"model={llm.name}", "report": f"model={llm.name}"}


def usable(provider: str, s) -> str | None:
    """None when the provider can be called, else the reason it cannot."""
    if provider == "mock":
        return None
    if provider == "anthropic" and not s.anthropic_api_key:
        return "ANTHROPIC_API_KEY is empty in .env"
    if provider == "openai" and not s.openai_api_key:
        return "OPENAI_API_KEY is empty in .env"
    if provider == "ollama":
        import httpx

        try:
            httpx.get(f"{s.ollama_base_url}/api/tags", timeout=3).raise_for_status()
        except Exception as e:  # noqa: BLE001
            return f"Ollama is not reachable at {s.ollama_base_url} ({type(e).__name__})"
    if provider not in ("anthropic", "openai", "ollama"):
        return f"unknown provider '{provider}'"
    return None


def one_run(label: str, provider: str, model: str | None, claim: str, **extra: str | None) -> dict:
    from langgraph.checkpoint.memory import InMemorySaver

    from app.agent import graph as G
    from app.agent.llm import get_llm

    s = use_provider(provider, model, **extra)
    llm = get_llm(s, "text")
    vision = get_llm(s, "vision") if s.doc_reader_mode == "vision" else None
    graph = G.build_graph(llm, saver=InMemorySaver(), vision_llm=vision)
    steps, t0 = [], time.perf_counter()
    paused = False
    for ev in G._events(graph, {"claim_id": claim, "trace": []}, f"check-{label}"):
        if ev["type"] == "step":
            steps += ev["update"].get("trace", [])
        else:
            paused = True
    decision = {
        "decision": "approve",
        "comment": "Automated provider check: approving so the report is written.",
    }
    if paused:
        for ev in G._events(graph, G.Command(resume=decision), f"check-{label}"):
            if ev["type"] == "step":
                steps += ev["update"].get("trace", [])
    wall = time.perf_counter() - t0
    st = dict(graph.get_state({"configurable": {"thread_id": f"check-{label}"}}).values)
    return {
        "label": label,
        "provider": provider,
        "llm": llm,
        "vision": vision,
        "steps": steps,
        "state": st,
        "wall": wall,
        "models": step_models(s, llm, vision),
        "doc_reader": s.doc_reader_mode,
    }


def vision_facts(run: dict) -> dict:
    """What reached the model as images, and where the model's reading differed from the stored OCR."""
    calls = [c for c in getattr(run["llm"], "call_log", []) if c["task"] == "doc_extract"]
    diffs = []
    for d in (run["state"].get("doc_findings") or {}).get("documents", []):
        for f in d["fields"]:
            if "stored OCR read" in (f.get("note") or ""):
                diffs.append(f"{d['doc_type']}.{f['field_name']}: {f['note']}")
    return {
        "doc_extract_calls": len(calls),
        "images_sent": sum(c["images"] for c in calls),
        "image_kb": round(sum(c["image_bytes"] for c in calls) / 1024, 1),
        "reads_that_differ_from_stored_ocr": diffs,
    }


def summarize(run: dict) -> dict:
    log = getattr(run["llm"], "call_log", [])
    v = run["state"].get("verdict") or {}
    return {
        "provider": run["provider"],
        "wall_seconds": round(run["wall"], 2),
        "llm_calls": len(log),
        "schema_failures": sum(not c["ok"] for c in log),
        "llm_seconds": round(sum(c["seconds"] for c in log), 2),
        "tokens": sum(c.get("tokens") or 0 for c in log) or None,
        "models": sorted({c["model"] for c in log if c.get("model")}),
        "doc_reader": run["doc_reader"],
        "model_per_step": run["models"],
        "vision": vision_facts(run),
        "failed_steps": [s["node"] for s in run["steps"] if s["status"] == "failed"],
        "risk": v.get("risk"),
        "confidence": v.get("confidence"),
        "recommended_action": v.get("recommended_action"),
        "final_action": run["state"].get("final_action"),
        "evidence": v.get("evidence"),
        "doc_mismatches": (run["state"].get("doc_findings") or {}).get("summary"),
    }


def seconds(step: dict) -> float:
    from datetime import datetime

    return (
        datetime.fromisoformat(step["finished_at"]) - datetime.fromisoformat(step["started_at"])
    ).total_seconds()


def outcome(task: str, tries: list[dict], step_status: str | None) -> str:
    """One line for how the model's text fared: accepted (which attempt), fell back, or failed with no verdict."""
    ok = [c for c in tries if c["ok"]]
    if ok:
        n = ok[0]["attempt"]
        return f"ACCEPTED on attempt {n} ({'first try' if n == 1 else 'after the retry'})"
    if task == "investigate":
        # the step status says what happened: a model failure must never leave a person with "no verdict"
        return "FAILED: no verdict" if step_status == "failed" else "FELL BACK to the deterministic verdict"
    return "FAILED twice: the report is the template alone"


def show(run: dict, out_dir: Path) -> None:
    print(f"\n=== {run['label']} run ({run['provider']}) ===")
    for s in run["steps"]:
        t = f"{seconds(s):6.2f}s"
        used = run["models"].get(s["node"])
        print(f"  {s['node']:<12}{s['status']:<9}{t}  tokens={s.get('tokens')}  {s['summary']}")
        if used:
            print(f"  {'':<12}{'':<9}{'':<7}  uses: {used}")
    status = {st["node"]: st["status"] for st in run["steps"]}
    for task, node, label in (
        ("investigate", "investigate", "verdict"),
        ("report_summary", "report", "report summary"),
    ):
        tries = [c for c in getattr(run["llm"], "call_log", []) if c["task"] == task]
        if not tries:
            continue
        how = outcome(task, tries, status.get(node))
        print(f"  {label}: {how}")
        for c in tries:
            print(
                f"    attempt {c['attempt']}: {'accepted' if c['ok'] else 'rejected: ' + str(c['error'])}  ({c['seconds']}s)"
            )
            if c.get("text"):  # the full text the model wrote, next to the reason it was rejected
                print("      model text: " + str(c["text"]).replace("\n", "\n                  "))
    v = run["state"].get("verdict") or {}
    print(
        f"\n  verdict: risk={v.get('risk')} confidence={v.get('confidence')} action={v.get('recommended_action')}"
    )
    print(f"  summary: {v.get('summary')}")
    for r in v.get("reasons", []):
        print(f"   - {r}")
    print(f"  evidence ids: {v.get('evidence')}")
    report = run["state"].get("report") or ""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{run['label']}.md").write_text(report)
    print(f"\n  report ({len(report)} chars, saved to {out_dir / (run['label'] + '.md')}):\n")
    print("    " + report.replace("\n", "\n    "))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--claim", default="DEMO-CLM-011549")
    ap.add_argument("--provider")
    ap.add_argument("--model", help="LLM_MODEL: fallback for --text-model and --vision-model")
    ap.add_argument("--text-model", help="TEXT_MODEL: investigate and report")
    ap.add_argument(
        "--vision-model", help="VISION_MODEL: reads document images (only with --doc-reader vision)"
    )
    ap.add_argument(
        "--doc-reader",
        choices=["stored", "tesseract", "vision"],
        help="DOC_READER (default: .env, else stored)",
    )
    a = ap.parse_args()
    per_step = {"text_model": a.text_model, "vision_model": a.vision_model, "doc_reader": a.doc_reader}
    from app.config import get_settings

    provider = (a.provider or get_settings().llm_provider).lower()
    out_dir = get_settings().var_dir / "llm_check"
    mock = one_run("mock", "mock", None, a.claim)
    show(mock, out_dir)
    if provider == "mock":
        print(
            "\nLLM_PROVIDER is 'mock' (and --provider was not given): no real provider to compare. "
            "Set LLM_PROVIDER and the key in .env, or pass --provider anthropic|openai|ollama."
        )
        return 2
    s = use_provider(provider, a.model, **per_step)
    print(
        f"\nprovider={provider}  text model={s.text_model or s.llm_model or '(default)'}  "
        f"vision model={s.vision_model or s.llm_model or '(default)'} (used only with DOC_READER=vision)  "
        f"doc reader={s.doc_reader_mode}"
    )
    why = usable(provider, s)
    if why:
        print(f"\nCannot run the {provider} check: {why}. Nothing was sent anywhere.")
        return 2
    tm = (s.text_model or s.llm_model or "default").replace(":", "-").replace("/", "-")
    real = one_run(f"{provider}-{tm}", provider, a.model, a.claim, **per_step)
    show(real, out_dir)
    sm, sr = summarize(mock), summarize(real)
    print("\n=== comparison ===")
    print(json.dumps({"mock": sm, "real": sr}, indent=2, default=str))
    (out_dir / "comparison.json").write_text(json.dumps({"mock": sm, "real": sr}, indent=2, default=str))
    print(f"\nFiles in {out_dir}: mock.md = built-in mock, {real['label']}.md = the real {provider} run.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
