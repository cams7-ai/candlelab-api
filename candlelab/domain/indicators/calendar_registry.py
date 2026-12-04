"""Registration/presentation for calendar statistics; calculations stay independent."""

from .factories import decimal_factory
from .calendar_components import (
    MonthlySeasonality,
    SeasonalityParameters,
    CalendarSeasonality,
    CALENDAR_OUTPUTS,
)
from candlelab.domain.strategy_types import Parameters


def register_calendar(registry, spec):
    registry["SEASONALITY_MONTH@1"] = spec(
        "Sazonalidade — estatísticas de um mês UTC",
        SeasonalityParameters,
        decimal_factory(MonthlySeasonality),
        (
            "mean_return_pct",
            "stddev_sample_pct",
            "sample_count",
            "last_return_pct",
            "last_month_time_ms",
        ),
        "open_close_time",
        "COMPLETE_CONTIGUOUS_UTC_MONTHS_CLOSE_OVER_OPEN_RETURN_PERCENT_SELECTED_MONTH_EXPANDING_MEAN_SAMPLE_DDOF1_AT_FINAL_CLOSE_NO_BACKFILL",
    )

    registry["SEASONALITY_CALENDAR@1"] = spec(
        "Sazonalidade — tabela dos 12 meses UTC",
        Parameters,
        decimal_factory(lambda p: CalendarSeasonality()),
        CALENDAR_OUTPUTS,
        "open_close_time",
        "TWELVE_COMPLETE_CONTIGUOUS_UTC_MONTH_GROUPS_EXPANDING_MEAN_SAMPLE_DDOF1_AT_FINAL_CLOSE_NO_BACKFILL",
    )


def calendar_presentation(indicator_id, output, key):
    from candlelab.domain.series import SeriesDescriptor

    if indicator_id == "SEASONALITY_CALENDAR@1":
        month, metric = output.split("_", 1)
        label = {
            "mean_return_pct": "Média (%)",
            "stddev_sample_pct": "Desvio amostral (%)",
            "sample_count": "Meses completos",
        }[metric]
        return SeriesDescriptor(
            label=f"{key} · {month[1:]} · {label}",
            unit="count" if metric == "sample_count" else "percent",
            pane=key + "_" + metric,
            style="line",
        ).model_dump(mode="json")
    if indicator_id != "SEASONALITY_MONTH@1":
        return None
    label = dict(
        mean_return_pct="Retorno médio mensal (%)",
        stddev_sample_pct="Desvio amostral (%)",
        sample_count="Meses completos na amostra",
        last_return_pct="Último retorno mensal (%)",
        last_month_time_ms="Origem do último mês (UTC ms)",
    )[output]
    unit, pane = "percent", key
    if output == "sample_count":
        unit, pane = "count", key + "_samples"
    elif output == "last_month_time_ms":
        unit, pane = "timestamp_ms", key + "_time"
    elif output == "stddev_sample_pct":
        pane = key + "_deviation"
    return SeriesDescriptor(
        label=f"{key} · {label}", unit=unit, pane=pane, style="line"
    ).model_dump(mode="json")
