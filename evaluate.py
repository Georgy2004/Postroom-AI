import csv
import json
import re
import time
import uuid
from pathlib import Path

from langchain_core.callbacks import BaseCallbackHandler

from linkedin_agent import app, llm, read_source

PAUSE_SECONDS = 30  # spacing between cases, to stay under free-tier rate limits


class Usage(BaseCallbackHandler):
    def __init__(self):
        self.calls, self.tokens = 0, 0

    def on_llm_end(self, response, **kwargs):
        self.calls += 1
        usage = (response.llm_output or {}).get("token_usage") or {}
        self.tokens += usage.get("total_tokens", 0)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower())


def found(post: str, item) -> bool:
    options = item if isinstance(item, list) else [item]  # a list means "any of these is fine"
    return any(norm(o) in post for o in options)


def run_case(case: dict) -> dict:
    usage = Usage()
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "callbacks": [usage]}
    started = time.time()

    payload = {"topic": case["topic"], "variants": [], "want_visual": False, "ask_questions": False}
    if case.get("post_type"):
        payload["post_type"] = case["post_type"]
    if case.get("source_path"):
        path = Path(case["source_path"])
        payload["source_text"] = read_source(path.name, path.read_text(encoding="utf-8"))

    out = app.invoke(payload, config)
    if out.get("missing"):
        return {"id": case["id"], "status": "asked_questions"}
    post = norm(out["final_post"])
    must = case.get("must_include", [])
    hits = [m for m in must if found(post, m)]
    banned = [b for b in case.get("must_not_include", []) if found(post, b)]
    report = out["fact_report"]

    return {
        "id": case["id"],
        "status": "ok",
        "facts_covered": round(len(hits) / len(must), 2) if must else "",
        "banned_hits": len(banned),
        "unsupported_claims": len(report["unsupported"]),
        "number_warnings": len(report["number_warnings"]),
        "critic_score": out["best"]["score"],
        "revisions": out.get("iteration", 0),
        "chars": len(out["final_post"]),
        "llm_calls": usage.calls,
        "tokens": usage.tokens,
        "seconds": round(time.time() - started, 1),
    }


if __name__ == "__main__":
    if not llm:
        raise SystemExit("Set GROQ_API_KEY in .env for the live evaluation.")
    cases = json.loads(Path("eval_set.json").read_text(encoding="utf-8"))
    rows = []
    for i, case in enumerate(cases):
        print(f"[{i + 1}/{len(cases)}] {case['id']}")
        try:
            rows.append(run_case(case))
        except Exception as error:
            rows.append({"id": case["id"], "status": f"error: {type(error).__name__}"})
        if i < len(cases) - 1:
            time.sleep(PAUSE_SECONDS)

    fields = [
        "id",
        "status",
        "facts_covered",
        "banned_hits",
        "unsupported_claims",
        "number_warnings",
        "critic_score",
        "revisions",
        "chars",
        "llm_calls",
        "tokens",
        "seconds",
    ]
    with open("eval_results.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    ok = [r for r in rows if r["status"] == "ok"]
    print(f"\n{len(ok)}/{len(rows)} cases finished")
    for key in ["facts_covered", "unsupported_claims", "critic_score", "revisions", "tokens", "seconds"]:
        values = [r[key] for r in ok if r.get(key) not in ("", None)]
        if values:
            print(f"avg {key}: {sum(values) / len(values):.2f}")
