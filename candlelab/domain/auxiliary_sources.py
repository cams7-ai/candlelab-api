"""One coverage and instrument contract for auxiliary strategy leaves."""

from candlelab.domain.combinations import auxiliary_sources
from candlelab.domain.tutorial_data import rows_from_json
from candlelab.domain.errors import invalid

COVERAGE_MESSAGE = (
    "Forneça exatamente uma observação por abertura do dataset, sem faltas ou timestamps extras."
)
BTC_RELATIVE_STRATEGIES = frozenset({"PAIRS_TRADING", "MOMENTUM_RANKING", "RANKING_CONFIRMATION"})


def validate_auxiliary_sources(
    strategy_id, parameters, candles, symbol, *, coverage_message=COVERAGE_MESSAGE
):
    sources = list(auxiliary_sources(strategy_id, parameters))
    if not sources:
        return sources
    times = {c.open_time_ms for c in candles}
    for source_id, source in sources:
        kind = source_id.split("@", 1)[0]
        if set(rows_from_json(source["auxiliary_json"], kind)) != times:
            raise invalid("auxiliary_json", coverage_message)
        if kind in BTC_RELATIVE_STRATEGIES and symbol != "BTCUSDT":
            raise invalid("strategy_id", "Esta estratégia relativa exige dataset BTCUSDT.")
    return sources
