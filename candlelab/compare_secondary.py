"""Local, fixed-plan secondary-filter comparison. Never queues runs or selects a winner.

Example: python -m candlelab.compare_secondary --primary-run primary.json
 --secondary-run secondary.json --primary-candles main.json --secondary-candles lower.json
 --output /tmp/comparison
Inputs are read-only API snapshots. The chronological split is retrospective:
previously inspected data is not an independent out-of-sample validation.
"""

import argparse
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal as D, localcontext
from pathlib import Path

from candlelab.domain.candles import Candle
from candlelab.domain.engine import simulate
from candlelab.domain.numbers import MONEY_CONTEXT, wire
from candlelab.domain.secondary_signals import (
    CONTRACT,
    PREVIOUS_CONTRACT,
    SecondarySignals,
    simulate_secondary,
)

FILTER_LABELS = {
    "trend_filter": "tendência do principal",
    "confirmation_filter": "confirmação de alta",
    "body_filter": "corpo mínimo",
    "cooldown_filter": "pausa entre entradas",
}
FILTERS = tuple(FILTER_LABELS)


def _net_pnl(summary, initial_cash):
    with localcontext(MONEY_CONTEXT):
        return wire(D(summary["final_equity"]) - initial_cash)


def _utc(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class ComparisonCase:
    name: str
    config: SecondarySignals | None
    contract: str = CONTRACT


def comparison_cases(config):
    enabled = dict.fromkeys(FILTERS, True)
    aligned = config.model_copy(update={"warmup_basis": "primary", **enabled})
    historical = config.model_copy(update={"warmup_basis": "secondary", **enabled})
    return [
        ComparisonCase("Principal", None),
        ComparisonCase("Secundário histórico @2", historical, PREVIOUS_CONTRACT),
        ComparisonCase("Secundário alinhado", aligned),
        *[
            ComparisonCase(f"Sem {FILTER_LABELS[key]}", aligned.model_copy(update={key: False}))
            for key in FILTERS
        ],
        ComparisonCase(
            "Sem filtros adicionais", aligned.model_copy(update=dict.fromkeys(FILTERS, False))
        ),
    ]


def compare_secondary(
    primary,
    secondary,
    parameters,
    config,
    *,
    initial_cash,
    fee_rate,
    quantity_step,
    strategy_id="TV_BAR_UP_DOWN@1",
):
    """Fixed ablations, shared context and reset portfolios in the final temporal slice."""
    if strategy_id != "TV_BAR_UP_DOWN@1":
        raise ValueError("Esta comparação controla o aquecimento explícito do TV_BAR_UP_DOWN@1.")
    if parameters.get("end_policy", "keep_open") != "keep_open":
        raise ValueError(
            "Use keep_open nos dois modos para comparar as janelas sem liquidações distintas."
        )
    warmup = parameters.get("warmup_bars", 240)
    if type(warmup) is not int or not 0 <= warmup < len(primary) - 2:
        raise ValueError("São necessários ao menos três candles principais após o aquecimento.")
    # Split fixed in advance: 70% of the post-warmup bars, then the final 30%.
    split = warmup + max(1, (len(primary) - warmup) * 7 // 10)
    if split > 10000:
        raise ValueError(
            "O recorte exige aquecimento acima do limite de 10.000 candles principais."
        )
    cases = comparison_cases(config)
    results = []
    windows = [
        ("completo", primary, secondary, warmup),
        (
            "calibração retrospectiva",
            primary[:split],
            [c for c in secondary if c.close_time_ms <= primary[split - 1].close_time_ms],
            warmup,
        ),
        ("verificação temporal retrospectiva", primary, secondary, split),
    ]
    for name, main, lower, gate in windows:
        for case in cases:
            if case.contract == PREVIOUS_CONTRACT and name != "completo":
                continue  # Historical mode has a different tradable window, so is not a matched control.
            local_parameters = dict(parameters, warmup_bars=gate)
            args = (main, strategy_id, local_parameters, initial_cash, fee_rate, quantity_step)
            result = (
                simulate(*args)
                if case.config is None
                else simulate_secondary(
                    *args,
                    secondary_candles=lower,
                    secondary_config=case.config.model_dump(),
                    secondary_contract=case.contract,
                    base_runner=simulate,
                )
            )
            summary = result["summary"]
            results.append(
                dict(
                    window=name,
                    variant=case.name,
                    contract=case.contract if case.config else "PRINCIPAL",
                    secondary_config=case.config.model_dump() if case.config else None,
                    warmup_primary_bars=gate if case.contract != PREVIOUS_CONTRACT else None,
                    start_ms=(
                        lower[gate].open_time_ms
                        if case.contract == PREVIOUS_CONTRACT
                        else main[gate].open_time_ms
                    ),
                    end_ms=main[-1].close_time_ms,
                    summary=summary,
                    pnl=_net_pnl(summary, initial_cash),
                )
            )
    return dict(
        plan="FIXED_ABLATION_70_30@1",
        initial_cash=str(initial_cash),
        fee_rate=str(fee_rate),
        quantity_step=str(quantity_step),
        strategy_id=strategy_id,
        original_parameters=parameters,
        post_warmup_bars=len(primary) - warmup,
        calibration_bars=split - warmup,
        validation_bars=len(primary) - split,
        limitations=[
            "Recorte retrospectivo de dados já examinados; não é validação independente fora da amostra.",
            "Carteiras reiniciadas e custos preservados em cada cenário e recorte.",
            "A linha histórica @2 preserva o aquecimento original e não integra a comparação com janela alinhada.",
            "Nenhuma configuração é escolhida ou aplicada automaticamente pelo maior lucro.",
            "Aquecimento usa história anterior ao recorte; períodos da estratégia continuam no intervalo secundário.",
            "Poucas operações e uma janela curta não comprovam rentabilidade.",
        ],
        results=results,
    )


def render_report(report):
    lines = [
        "# Comparação controlada dos candles secundários",
        "",
        "Plano: `" + report["plan"] + "`.",
        "",
        f"Após o aquecimento: {report['post_warmup_bars']} candles principais; "
        f"calibração: {report['calibration_bars']}; verificação: {report['validation_bars']}.",
        "",
    ]
    lines += ["- " + line for line in report["limitations"]]
    lines += ["", "O resultado líquido já inclui taxas; não descontá-las novamente.", ""]
    for window in dict.fromkeys(item["window"] for item in report["results"]):
        selected = next(item for item in report["results"] if item["window"] == window)
        lines += [
            "## " + window.capitalize(),
            "",
            f"Referência temporal: {_utc(selected['start_ms'])} até {_utc(selected['end_ms'])}.",
            "",
            "| Cenário | P&L USDT | Retorno | Taxas USDT | Trades fechados | Posição final BTC |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for item in report["results"]:
            if item["window"] != window:
                continue
            s = item["summary"]
            lines.append(
                f"| {item['variant']} | {D(item['pnl']):.4f} | {D(s['return_pct']):.4f}% | {D(s['total_fees']):.4f} | {s['closed_trades']} | {s['final_position_qty']} |"
            )
    lines += ["", "Configurações, períodos e valores integrais estão em comparison.json."]
    return "\n".join(lines) + "\n"


def _candles(path):
    raw = json.loads(Path(path).read_text())
    if isinstance(raw, dict):
        raw = raw["items"]
    # These fields are not exposed by the OHLCV API and are unused by Bar up/down.
    defaults = dict(
        quote_volume="0", trade_count=0, taker_base_volume="0", taker_quote_volume="0", reserved="0"
    )
    return [Candle.from_document(dict(defaults, **row)) for row in raw]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("primary-run", "secondary-run", "primary-candles", "secondary-candles", "output"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    reference = json.loads(Path(args.primary_run).read_text())
    other = json.loads(Path(args.secondary_run).read_text())
    a, b = reference["run"], other["run"]
    if (
        a["strategy_id"] != b["strategy_id"]
        or a["parameters"] != b["parameters"]
        or a["dataset_snapshot"] != b["dataset_snapshot"]
        or reference["session"]["initial_cash"] != other["session"]["initial_cash"]
        or reference["session"]["fee_rate"] != other["session"]["fee_rate"]
        or a["policy"].get("quantity_step") != b["policy"].get("quantity_step")
        or a["policy"].get("forced_end_policy")
        or b["policy"].get("forced_end_policy")
        or a["policy"].get("execution_profile")
        or b["policy"].get("execution_profile")
    ):
        parser.error(
            "Use o mesmo principal, estratégia, parâmetros e custos nativos nas duas referências."
        )
    report = compare_secondary(
        _candles(args.primary_candles),
        _candles(args.secondary_candles),
        a["parameters"],
        SecondarySignals.model_validate_json(b["policy"]["secondary_signals"]),
        initial_cash=D(reference["session"]["initial_cash"]),
        fee_rate=D(reference["session"]["fee_rate"]),
        quantity_step=D(a["policy"]["quantity_step"]),
        strategy_id=a["strategy_id"],
    )
    report["reference_runs"] = [a["id"], b["id"]]
    report["inputs"] = {key: str(value) for key, value in vars(args).items() if key != "output"}
    report["snapshots"] = dict(
        primary=a["dataset_snapshot"],
        secondary_dataset_id=b["policy"]["secondary_dataset_id"],
        secondary_content_hash=b["policy"]["secondary_content_hash"],
    )
    destination = Path(args.output)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "comparison.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    (destination / "comparison.md").write_text(render_report(report))
    print(destination / "comparison.md")


if __name__ == "__main__":
    main()
