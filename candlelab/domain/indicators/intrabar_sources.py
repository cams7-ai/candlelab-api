"""Stream immutable minute sources to each main candle's close, without lookahead."""

from candlelab.domain.errors import invalid
from .intrabar_components import IntrabarParameters, MINUTE_MS
from .session_components import DAY_MS, UniformClock

INTRABAR_IDS = frozenset({"UP_DOWN_INTRABAR@1", "VOLUME_DELTA_INTRABAR@1", "CVD_INTRABAR@1"})
MINUTE_SOURCE_IDS = INTRABAR_IDS | {"PRIOR_DAY_VOLUME_PROFILE@1"}


def intrabar_source_reader(candles, indicator_id, parameters, heartbeat=None, calculate=True):
    from .runtime import IndicatorGraph

    p = IntrabarParameters.model_validate(parameters)
    span = p.aggregate_minutes * MINUTE_MS
    source = iter(candles)
    pending = next(source, None)
    expected = None
    count = 0
    clock = UniformClock()
    read = IndicatorGraph().prepare(indicator_id, parameters) if calculate else None

    def consume(c):
        nonlocal pending, expected, count
        step = c.close_time_ms - c.open_time_ms + 1
        if (
            step not in (MINUTE_MS, 5 * MINUTE_MS, 60 * MINUTE_MS)
            or step != MINUTE_MS
            and step != span
        ):
            raise invalid(
                "aggregate_minutes",
                "Use sessão de 1m, 5m ou 1h; em 5m/1h, a duração agregada deve coincidir com o intervalo da sessão.",
            )
        clock.update(c)
        if expected is None:
            start = (
                c.open_time_ms
                // (DAY_MS if indicator_id == "CVD_INTRABAR@1" else span)
                * (DAY_MS if indicator_id == "CVD_INTRABAR@1" else span)
            )
            if pending is None or pending.open_time_ms > start:
                raise invalid(
                    "dataset_sources",
                    "A fonte de 1m deve cobrir o início da agregação; para CVD, comece à meia-noite UTC ou antes.",
                )
            expected = pending.open_time_ms
        result = None
        while pending is not None and pending.close_time_ms <= c.close_time_ms:
            if (
                pending.open_time_ms != expected
                or pending.open_time_ms % MINUTE_MS
                or pending.close_time_ms != pending.open_time_ms + MINUTE_MS - 1
            ):
                raise invalid(
                    "dataset_sources",
                    "A fonte deve conter candles completos de 1m, ordenados e sem lacunas ou duplicatas.",
                )
            if read:
                result = read(pending)
            expected += MINUTE_MS
            count += 1
            if heartbeat and count % 100 == 0:
                heartbeat()
            pending = next(source, None)
        if expected != c.close_time_ms + 1:
            raise invalid(
                "dataset_sources",
                "A fonte de 1m não cobre todos os minutos até o fechamento de cada candle principal.",
            )
        return result

    return consume


def validate_intrabar_source(source, main, indicator_id, parameters):
    read = intrabar_source_reader(source, indicator_id, parameters, calculate=False)
    for candle in main:
        read(candle)
