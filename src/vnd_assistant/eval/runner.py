"""Прогон корзины: каждое изменение промпта, индекса или модели проверяется этим скриптом."""

import json
import subprocess
from datetime import datetime
from pathlib import Path

from vnd_assistant.eval.dataset import load_golden
from vnd_assistant.eval.metrics import ACCEPTANCE, aggregate, question_metrics
from vnd_assistant.pipeline import Assistant, answer_to_dict


def git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], stderr=subprocess.DEVNULL, text=True
        ).strip()
    except Exception:
        return ""


def run_eval(assistant: Assistant, golden: Path, out_dir: Path, name: str = "") -> Path:
    items = load_golden(golden)
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + (f"-{name}" if name else "")
    run_dir = out_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    per_question = []
    for item in items:
        answer = assistant.answer(item.question, item.history_turns())
        per_question.append(
            {
                "id": item.id,
                "question": item.question,
                "tags": item.tags,
                "expected_clause_ids": item.expected_clause_ids,
                "metrics": question_metrics(item, answer),
                **answer_to_dict(answer),
            }
        )

    metrics = aggregate([q["metrics"] for q in per_question])
    config = assistant.config()
    sha = git_sha()

    (run_dir / "metrics.json").write_text(
        json.dumps(
            {"run_id": run_id, "git_sha": sha, "golden": str(golden), "config": config, "metrics": metrics},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    with (run_dir / "per_question.jsonl").open("w", encoding="utf-8") as f:
        for q in per_question:
            f.write(json.dumps(q, ensure_ascii=False) + "\n")

    if hasattr(assistant.store, "save_eval_run"):
        assistant.store.save_eval_run(
            run_id,
            sha,
            str(golden),
            config,
            metrics,
            [
                {"id": q["id"], "metrics": q["metrics"], "answer": q["text"], "retrieved": q["retrieved"]}
                for q in per_question
            ],
        )
    return run_dir


def load_run(run_dir: Path) -> dict:
    return json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))


def compare_runs(baseline_dir: Path, candidate_dir: Path) -> str:
    base, cand = load_run(baseline_dir)["metrics"], load_run(candidate_dir)["metrics"]
    lines = [f"{'метрика':32} {'baseline':>10} {'кандидат':>10} {'Δ':>9}"]
    for key in base:
        b, c = base.get(key), cand.get(key)
        if isinstance(b, (int, float)) and isinstance(c, (int, float)):
            lines.append(f"{key:32} {b:>10.4g} {c:>10.4g} {c - b:>+9.4g}")
        else:
            lines.append(f"{key:32} {str(b):>10} {str(c):>10}")
    lines.append("")
    lines.append(acceptance_report(cand, base))
    return "\n".join(lines)


def acceptance_report(metrics: dict, baseline: dict | None = None) -> str:
    rows = ["Критерии приёмки:"]
    doc_hit = metrics.get("router_hit") or metrics.get("doc_hit_at_1") or 0.0
    rows.append(_check("правильный документ ≥ 90%", doc_hit >= ACCEPTANCE["doc_hit_at_1"], f"{doc_hit:.1%}"))
    if baseline is not None:
        gain = 100 * (
            (metrics.get("answer_from_correct_clauses") or 0)
            - (baseline.get("answer_from_correct_clauses") or 0)
        )
        rows.append(
            _check(
                "прирост «ответ из верных пунктов» ≥ +20 п.п.",
                gain >= ACCEPTANCE["answer_from_correct_clauses_gain_pp"],
                f"{gain:+.1f} п.п.",
            )
        )
    defects = metrics.get("citation_defects_total", 0)
    rows.append(_check("утверждений без ссылки нет", defects == 0, str(defects)))
    return "\n".join(rows)


def _check(title: str, ok: bool, value: str) -> str:
    return f"  [{'x' if ok else ' '}] {title}: {value}"
