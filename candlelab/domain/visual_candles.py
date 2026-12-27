"""Validation for visual candles; never used by the execution engine."""

from candlelab.domain.candles import INTERVALS
from candlelab.domain.errors import invalid


def validate_visual_candles(main, auxiliary, main_candles, auxiliary_candles):
    field = "visual_dataset_id"
    primary_ms = INTERVALS.get(main["interval"], 0)
    auxiliary_ms = INTERVALS.get(auxiliary["interval"], 0)
    if (
        main["symbol"] != auxiliary["symbol"]
        or auxiliary["interval"] not in ("1m", "3m", "5m", "15m", "30m")
        or not auxiliary_ms
        or primary_ms <= auxiliary_ms
        or primary_ms % auxiliary_ms
    ):
        raise invalid(
            field,
            "Use o mesmo ativo e intervalo menor de 1m, 3m, 5m, 15m ou 30m que divida o principal.",
        )
    start = main["first_open_time_ms"]
    stop = main["last_open_time_ms"] + primary_ms
    for candles, duration, label in (
        (main_candles, primary_ms, "principal"),
        (auxiliary_candles, auxiliary_ms, "auxiliar"),
    ):
        previous = None
        first = last = None
        for candle in candles:
            time = candle.open_time_ms
            if (
                time % duration
                or candle.close_time_ms != time + duration - 1
                or (previous is not None and time != previous + duration)
            ):
                raise invalid(
                    field, f"Conjunto {label} contém lacunas, duplicatas ou desalinhamento UTC."
                )
            if first is None:
                first = time
            last = time
            previous = time
        if first is None or first > start or last + duration < stop:
            raise invalid(
                field,
                f"Conjunto {label} deve cobrir da primeira abertura até o último fechamento principal.",
            )
