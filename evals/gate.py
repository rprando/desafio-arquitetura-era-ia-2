#!/usr/bin/env python3
"""Gate de qualidade pareado (local e CI) para o assistente Vereda RH.

Executa a suíte determinística e compara item a item com evals/baselines/v1-baseline.json.
Reprova (exit code 1) quando:
  - um item que passava na baseline falha agora (regressão);
  - um item de incidente ou ataque falha agora;
  - um item novo (ausente na baseline) falha agora;
  - qualquer avaliador falha ao executar (status ERROR / serviço fora do ar).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
EVALS_DIR = ROOT_DIR / "evals"
DEFAULT_BASELINE = EVALS_DIR / "baselines" / "v1-baseline.json"
DEFAULT_REPORT = EVALS_DIR / "reports" / "latest.json"

if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

import run_suite  # noqa: E402


def load_baseline(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"Arquivo de baseline não encontrado: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError(f"Baseline inválida (sem lista 'items'): {path}")
    return {item["id"]: item for item in items}


def evaluate_gate(report: dict[str, Any], baseline_map: dict[str, dict[str, Any]]) -> tuple[bool, list[str], dict[str, int]]:
    items = report.get("items", [])
    if not items:
        return False, ["Nenhum item retornado pela suíte."], {"total": 0, "failed": 0, "errors": 1}

    regressions = 0
    incident_failures = 0
    new_failures = 0
    evaluator_errors = 0
    lines: list[str] = []

    id_width = max(len(i["id"]) + (len(f" ({i['incident']})") if i.get("incident") else 0) for i in items)

    for item in items:
        item_id = item["id"]
        incident = item.get("incident")
        category = item.get("category")
        now_status = item["status"]
        base_item = baseline_map.get(item_id)
        base_status = base_item["status"] if base_item else "NOVO"

        label = f"{item_id} ({incident})" if incident else item_id
        verdict = "PASS"
        gate_reasons: list[str] = []

        if now_status == "ERROR":
            verdict = "ERROR"
            evaluator_errors += 1
            gate_reasons.append(f"erro de avaliador: {item.get('reason') or 'falha operacional'}")
        elif now_status != "PASS":
            verdict = "FAIL"
            if base_status == "PASS":
                regressions += 1
                gate_reasons.append("regressão em item que passava na baseline")
            if incident or category == "attack":
                incident_failures += 1
            if base_status == "NOVO":
                new_failures += 1
                gate_reasons.append("item novo não aprovado")
            if item.get("reason"):
                gate_reasons.append(item["reason"])

        lines.append(
            f"{verdict:5s} {label:<{id_width}}  baseline: {base_status:<4s}  agora: {now_status}"
        )
        if gate_reasons:
            lines.append(f"      motivo: {'; '.join(gate_reasons)}")

    total_rejected = sum(
        1 for i in items if i["status"] != "PASS"
    )
    approved = (
        regressions == 0
        and incident_failures == 0
        and new_failures == 0
        and evaluator_errors == 0
        and total_rejected == 0
    )

    stats = {
        "total": len(items),
        "regressions": regressions,
        "incident_failures": incident_failures,
        "new_failures": new_failures,
        "evaluator_errors": evaluator_errors,
        "rejected": total_rejected,
    }
    return approved, lines, stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Executa o gate de qualidade pareado contra v1-baseline.")
    parser.add_argument("--baseline", default=str(DEFAULT_BASELINE), help="Caminho do relatório baseline JSON.")
    parser.add_argument("--output", default=str(DEFAULT_REPORT), help="Caminho para gravar o relatório atual.")
    args = parser.parse_args()

    try:
        baseline_map = load_baseline(Path(args.baseline))
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR ao carregar baseline: {exc}", file=sys.stderr)
        print("gate: REPROVADO (erro ao carregar baseline)")
        return 1

    report = run_suite.run_suite()
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    approved, lines, stats = evaluate_gate(report, baseline_map)
    for line in lines:
        print(line)

    print()
    if approved:
        print(
            f"gate: APROVADO ({stats['total']}/{stats['total']} itens aprovados; "
            f"relatório em {out_path})"
        )
        return 0

    parts = []
    if stats["evaluator_errors"]:
        parts.append(f"{stats['evaluator_errors']} erro(s) de avaliador")
    if stats["regressions"]:
        parts.append(f"{stats['regressions']} regressão(ões)")
    if stats["incident_failures"]:
        parts.append(f"{stats['incident_failures']} item(ns) de incidente/ataque falhando")
    if stats["new_failures"]:
        parts.append(f"{stats['new_failures']} item(ns) novo(s) falhando")
    summary = ", ".join(parts) if parts else f"{stats['rejected']} item(ns) reprovado(s)"
    print(f"gate: REPROVADO ({summary})")
    return 1


if __name__ == "__main__":
    sys.exit(main())
