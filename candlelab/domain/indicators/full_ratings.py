"""All 26 published Technical Ratings votes, retaining historical MA-only version."""

from collections import deque
from decimal import Decimal as D
from typing import Literal
from candlelab.domain.strategy_types import Parameters
from .report_components import TechnicalRating
from .extended import FirstEMA


class RatingsParameters(Parameters):
    group: Literal["all", "mas", "oscillators"] = "all"


OSCILLATORS = (
    "rsi",
    "stochastic",
    "cci",
    "adx",
    "ao",
    "momentum",
    "macd",
    "stoch_rsi",
    "williams",
    "bull_bear",
    "ultimate",
)
MA_VOTES = tuple(
    f"{kind}{p}_vote" for p in (10, 20, 30, 50, 100, 200) for kind in ("sma", "ema")
) + ("hma9_vote", "vwma20_vote", "ichimoku_vote")
OUTPUTS = (
    "rating",
    "ma_rating",
    "oscillator_rating",
    *MA_VOTES,
    *(name + "_vote" for name in OSCILLATORS),
)


def vote(buy, sell):
    return D(1) if buy else D(-1) if sell else D(0)


class FullRatings:
    def __init__(self, p):
        from .runtime import IndicatorGraph

        self.group = p.group
        self.mas = TechnicalRating(cloud_displacement=26)
        self.graph = IndicatorGraph()
        self.ema = FirstEMA(50)
        definitions = {
            "rsi": ("RSI@1", {}),
            "stochastic": ("STOCHASTIC@1", {}),
            "cci": ("CCI@1", {}),
            "adx": ("DMI@1", {}),
            "ao": ("AWESOME_OSCILLATOR@1", {}),
            "momentum": ("MOMENTUM@1", {"period": 10}),
            "macd": ("MACD@2", {}),
            "stoch_rsi": ("STOCH_RSI@1", {}),
            "williams": ("WILLIAMS_R@1", {}),
            "bull_bear": ("BULL_BEAR_POWER@1", {}),
            "ultimate": ("ULTIMATE_OSCILLATOR@1", {}),
        }
        self.readers = {name: self.graph.prepare(*args) for name, args in definitions.items()}
        self.history = deque(maxlen=2)

    def update(self, c):
        ma = self.mas.update(c)
        current = {name: read(c) for name, read in self.readers.items()}
        trend = self.ema.update(c.close)
        previous = self.history[-1] if self.history else None
        older = self.history[0] if len(self.history) == 2 else None
        votes = dict.fromkeys(OSCILLATORS)
        if previous is not None:
            for name, low, high in [("rsi", 30, 70), ("cci", -100, 100), ("williams", -80, -20)]:
                value = current[name]["value"]
                prior = previous[name]["value"]
                if value is not None and prior is not None:
                    votes[name] = vote(
                        value < low and value > prior, value > high and value < prior
                    )
            st = current["stochastic"]
            sr = current["stoch_rsi"]
            if st["k"] is not None and st["d"] is not None:
                votes["stochastic"] = vote(
                    st["k"] < 20 and st["d"] < 20 and st["k"] > st["d"],
                    st["k"] > 80 and st["d"] > 80 and st["k"] < st["d"],
                )
            if sr["k"] is not None and sr["d"] is not None:
                votes["stoch_rsi"] = vote(
                    c.close < trend and sr["k"] < 20 and sr["d"] < 20 and sr["k"] > sr["d"],
                    c.close > trend and sr["k"] > 80 and sr["d"] > 80 and sr["k"] < sr["d"],
                )
            ad = current["adx"]
            prior = previous["adx"]["adx"]
            if all(ad[k] is not None for k in ["plus_di", "minus_di", "adx"]) and prior is not None:
                votes["adx"] = vote(
                    ad["plus_di"] > ad["minus_di"] and ad["adx"] > 20 and ad["adx"] > prior,
                    ad["plus_di"] < ad["minus_di"] and ad["adx"] > 20 and ad["adx"] < prior,
                )
            ao = current["ao"]["value"]
            prior = previous["ao"]["value"]
            old = older["ao"]["value"] if older else None
            if ao is not None and prior is not None:
                votes["ao"] = vote(
                    ao > 0
                    and prior <= 0
                    or old is not None
                    and ao > 0
                    and prior > 0
                    and ao > prior
                    and prior < old,
                    ao < 0
                    and prior >= 0
                    or old is not None
                    and ao < 0
                    and prior < 0
                    and ao < prior
                    and prior > old,
                )
            moment = current["momentum"]["value"]
            prior = previous["momentum"]["value"]
            if moment is not None and prior is not None:
                votes["momentum"] = vote(moment > prior, moment < prior)
            macd = current["macd"]
            if macd["macd"] is not None and macd["signal"] is not None:
                votes["macd"] = vote(macd["macd"] > macd["signal"], macd["macd"] < macd["signal"])
            bb = current["bull_bear"]
            prior = previous["bull_bear"]
            if all(v is not None for v in [bb["bull"], bb["bear"], prior["bull"], prior["bear"]]):
                votes["bull_bear"] = vote(
                    c.close > trend and bb["bear"] < 0 and bb["bear"] > prior["bear"],
                    c.close < trend and bb["bull"] > 0 and bb["bull"] < prior["bull"],
                )
            uo = current["ultimate"]["value"]
            if uo is not None:
                votes["ultimate"] = vote(uo > 70, uo < 30)
        self.history.append(current)
        oscillator = (
            sum(votes.values()) / 11 if all(v is not None for v in votes.values()) else None
        )
        moving = ma.pop("rating")
        rating = (
            moving
            if self.group == "mas"
            else oscillator
            if self.group == "oscillators"
            else (moving + oscillator) / 2
            if moving is not None and oscillator is not None
            else None
        )
        return dict(
            rating=rating,
            ma_rating=moving,
            oscillator_rating=oscillator,
            **ma,
            **{name + "_vote": value for name, value in votes.items()},
        )


def register_full_ratings(registry, spec):
    from .factories import decimal_factory

    registry["TECHNICAL_RATINGS@2"] = spec(
        "Technical Ratings — 15 médias e 11 osciladores",
        RatingsParameters,
        decimal_factory(FullRatings),
        OUTPUTS,
        "ohlcv",
        "PUBLISHED_26_VOTES_GROUP_MEANS_ALL_EQUAL_GROUP_WEIGHT_EMA50_TREND_ICHIMOKU_CLOUD_SHIFT_26_FULL_WARMUP_NO_BACKFILL",
    )


def full_ratings_presentation(indicator_id, output, key):
    if indicator_id != "TECHNICAL_RATINGS@2":
        return None
    from candlelab.domain.series import SeriesDescriptor

    return SeriesDescriptor(
        label=f"{key} · {output}",
        unit="rating" if "rating" in output else "vote",
        pane=key,
        bounds=(-1, 1),
        style="histogram" if output.endswith("_vote") else "line",
    ).model_dump(mode="json")
