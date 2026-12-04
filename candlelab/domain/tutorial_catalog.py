"""Published tutorial catalog; no execution or portfolio state."""

from typing import Literal
from pydantic import Field
from candlelab.domain.components import RECIPES
from candlelab.domain.strategy_types import Window
from candlelab.domain.tutorial_data import number

# Numerical choices absent from the conceptual tutorial are published as editable defaults.
RISK = {"stop_pct": number("3", "Stop no fechamento (%)", "0.01", "100")}
TREND = {"short_window": (Window, 8), "long_window": (Window, 21)}
MOMENTUM = {"roc_period": (Window, 5), "ema_period": (Window, 10), "volume_period": (Window, 20)}
BANDS = {"period": (Window, 20), "deviations": number("2", "Desvios Bollinger", "0.1", "10")}
BREAKOUT = {
    "lookback": (Window, 20),
    "atr_period": (Window, 14),
    "atr_multiple": number("2", "Trailing ATR", "0.1", "20"),
    "min_atr_pct": number("0.1", "ATR mínimo (%)", "0", "100"),
}
GRID = {"lookback": (Window, 20), "levels": (Window, 5)}

DEFINITIONS = [
    (
        "TREND_FOLLOWING",
        "Trend Following",
        TREND,
        "EMA curta cruza acima da longa e preço acima de ambas; saída ao perder EMA longa.",
        "Congestão provoca cruzamentos falsos.",
    ),
    (
        "MOMENTUM",
        "Momentum",
        MOMENTUM,
        "ROC positivo crescente, EMA ascendente e volume acima da média anterior; saída na desaceleração.",
        "Entradas tardias podem sofrer reversão.",
    ),
    (
        "MEAN_REVERSION",
        "Mean Reversion",
        {**BANDS, "adx_period": (Window, 14), "adx_limit": number("25", "ADX máximo", "0", "100")},
        "Retorno à banda inferior com ADX baixo; saída na média.",
        "Tendência de baixa pode persistir.",
    ),
    (
        "GRID_TRADING",
        "Grid Trading",
        {
            **GRID,
            "spacing_mode": (
                Literal["range", "atr"],
                Field(
                    default="range",
                    title="Modo de espaçamento",
                    description="Por níveis mantém a grade original; ATR usa o multiplicador de espaçamento.",
                    json_schema_extra={"x-enum-labels": {"range": "Por níveis", "atr": "Por ATR"}},
                ),
            ),
            "atr_period": (Window, 14),
            "atr_multiple": number("1", "Espaçamento ATR", "0.1", "20"),
        },
        "Grade congelada na primeira janela; uma ordem por candle e um lote de inventário por ciclo.",
        "Ordens limitadas simuladas pelo OHLC; sem fila ou fills parciais.",
    ),
    (
        "BREAKOUT",
        "Breakout",
        BREAKOUT,
        "Fechamento acima da máxima anterior com filtro ATR; saída no nível rompido ou trailing ATR.",
        "Gaps e rompimentos falsos.",
    ),
    (
        "SWING_TRADING",
        "Swing Trading",
        {
            "lookback": (Window, 20),
            "min_reward_risk": number("2", "Retorno/risco mínimo", "0.1", "20"),
        },
        "Reação a suporte anterior com SMA20 e retorno/risco mínimo; saída na resistência.",
        "Suportes e resistências são extremos de janela anterior.",
    ),
    (
        "SCALPING",
        "Scalping",
        {
            "max_spread_bps": number("10", "Spread máximo (bps)", "0", "1000"),
            "target_pct": number("0.5", "Alvo (%)", "0.01", "100"),
            "max_hold": (Window, 3),
        },
        "Recuperação da VWAP diária UTC com spread estreito e fluxo positivo; alvo/stop/tempo.",
        "Candles não reproduzem latência; execução usa quotes auxiliares e capacidade.",
    ),
    (
        "ARBITRAGE",
        "Arbitragem",
        {
            "min_edge_bps": number("1", "Margem líquida mínima (bps)", "0", "1000"),
            "transfer_rate": number("0", "Custo proporcional adicional", "0", "0.5"),
        },
        "Compra no ask de A e venda simultânea no bid de B, ou direção inversa, se margem líquida positiva.",
        "Inventário pré-financiado nos mercados; duas pernas atômicas simuladas, sem transferências reais.",
    ),
    (
        "DCA",
        "DCA — compras periódicas",
        {"every_candles": (Window, 24), "start_index": (Window, 1)},
        "Três compras de orçamento igual (caixa inicial/3 incluindo taxa); não força venda.",
        "Acumulação mantém risco de queda; passo pode deixar saldo residual.",
    ),
    (
        "MARKET_MAKING",
        "Market Making",
        {},
        "Cotação passiva no bid/ask observado; próxima observação confirma fill explícito da ordem anterior.",
        "Flags devem corresponder à cotação anterior; fila e seleção adversa dependem da fonte importada.",
    ),
    (
        "PAIRS_TRADING",
        "Pairs Trading",
        {
            "period": (Window, 20),
            "entry_z": number("2", "Z-score de entrada", "0.1", "10"),
            "stop_z": number("4", "Z-score de stop", "0.2", "20"),
            "borrow_rate_per_candle": number("0.00001", "Empréstimo ETH por candle", "0", "0.1"),
        },
        "Z-score causal BTC/ETH: compra BTC e vende ETH a descoberto com nocionais iguais; encerra as duas pernas na normalização/stop.",
        "Simulação com colateral e empréstimo de ETH; não é execução Spot de uma carteira long/short real.",
    ),
    (
        "MACHINE_LEARNING",
        "Machine Learning",
        {
            "buy_probability": number("0.6", "Probabilidade de entrada", "0", "1"),
            "sell_probability": number("0.5", "Probabilidade de saída", "0", "1"),
        },
        "Compra acima do limiar externo; vende abaixo do limiar de saída ou stop.",
        "Modelo e probabilidades são importados; declaração temporal não comprova calibração ou validação.",
    ),
    (
        "EMA_ADX_ATR",
        "Trend Following + ADX + ATR",
        {
            **TREND,
            "atr_period": (Window, 14),
            "atr_multiple": number("2", "Trailing ATR", "0.1", "20"),
            "adx_limit": number("25", "ADX mínimo", "0", "100"),
        },
        "EMA curta acima da longa, ADX forte e confirmação de alta; saída por trailing ATR.",
        "ADX tem atraso; parâmetros precisam de validação fora da amostra.",
    ),
    (
        "RSI_BOLLINGER",
        "RSI + Bollinger Bands",
        {
            **BANDS,
            "rsi_period": (Window, 14),
            "recovery": number("30", "Recuperação RSI", "1", "99"),
        },
        "RSI cruza recuperação e preço retorna à banda inferior no mesmo candle; saída na média.",
        "Sobrevenda não garante reversão.",
    ),
    (
        "BREAKOUT_VOLUME_ATR",
        "Breakout + Volume + ATR",
        {
            **BREAKOUT,
            "volume_period": (Window, 20),
            "volume_multiple": number("1", "Volume relativo mínimo", "0.1", "100"),
        },
        "Rompimento da máxima anterior com volume maior que média anterior; saída no nível/trailing ATR.",
        "Volume também aumenta em rompimentos falsos.",
    ),
    (
        "MACD_EMA_RSI",
        "MACD + EMA + RSI",
        {
            "ema_period": (Window, 21),
            "rsi_period": (Window, 14),
            "rsi_min": number("40", "RSI mínimo", "0", "100"),
            "rsi_max": number("70", "RSI máximo", "0", "100"),
        },
        "MACD12/26 cruza sinal9, preço acima EMA21 e RSI na faixa; saída na perda de força MACD.",
        "Indicadores derivados do preço não são confirmações independentes.",
    ),
    (
        "GRID_ADX_ATR",
        "Grid + ADX + ATR",
        {
            **GRID,
            "atr_period": (Window, 14),
            "adx_limit": number("20", "ADX máximo", "0", "100"),
            "atr_multiple": number("1", "Espaçamento ATR", "0.1", "20"),
        },
        "Grade em regime ADX baixo, espaçamento ATR congelado; desliga em rompimento ou ADX forte.",
        "Uma ordem por candle, um lote por ciclo; ADX atrasado pode falhar.",
    ),
    (
        "MOMENTUM_RANKING",
        "Momentum + Ranking de moedas",
        {
            **MOMENTUM,
            "top_n": (Window, 3),
            "min_liquidity": number("1000000", "Liquidez mínima USDT", "0", "1000000000000"),
            "min_roc": number("0", "ROC mínimo (%)", "-100", "1000000"),
        },
        "Momentum confirmado e BTC elegível no ranking de ROC de universo líquido; sai quando perde seleção.",
        "Universo e retornos comparáveis são importados; viés de sobrevivência deve ser controlado.",
    ),
]


COMPONENT_FIELDS = {
    "RSI_CONFIRMATION": (
        "Confirmação RSI",
        {
            "rsi_period": (Window, 14),
            "rsi_confirmation_min": number("50", "Confirmação mínima RSI", "0", "100"),
        },
        "filter",
    ),
    "GRID_REGIME": (
        "Regime de grade ADX",
        {
            "atr_period": (Window, 14),
            "adx_limit": number("20", "ADX máximo", "0", "100"),
            "regime_action": (
                Literal["filter", "disable_grid"],
                Field(
                    default="filter",
                    title="Ação ao atingir o ADX máximo",
                    description="Filtrar compras permite retomar. Desativar grade encerra a posição e impede novas compras na grade desta composição.",
                    json_schema_extra={
                        "x-enum-labels": {
                            "filter": "Filtrar compras",
                            "disable_grid": "Desativar grade",
                        }
                    },
                ),
            ),
        },
        "filter",
    ),
    "RANKING_CONFIRMATION": (
        "Seleção por ranking",
        {
            "top_n": (Window, 3),
            "min_liquidity": number("1000000", "Liquidez mínima USDT", "0", "1000000000000"),
            "min_roc": number("0", "ROC mínimo (%)", "-100", "1000000"),
        },
        "filter",
    ),
    "EMA_DIRECTION": ("Direção EMA", {**RISK, **TREND}, "signal"),
    "ADX_CONFIRMATION": (
        "Confirmação ADX",
        {"atr_period": (Window, 14), "adx_limit": number("25", "ADX mínimo", "0", "100")},
        "filter",
    ),
    "BOLLINGER_RECOVERY": ("Recuperação Bollinger", {**RISK, **BANDS}, "signal"),
    "RSI_RECOVERY": (
        "Recuperação RSI",
        {"rsi_period": (Window, 14), "recovery": number("30", "Recuperação RSI", "1", "99")},
        "filter",
    ),
    "VOLUME_CONFIRMATION": (
        "Confirmação de volume",
        {
            "volume_period": (Window, 20),
            "volume_multiple": number("1", "Volume relativo mínimo", "0.1", "100"),
        },
        "filter",
    ),
    "MACD_SIGNAL": ("Sinal MACD", RISK, "signal"),
    "EMA_CONFIRMATION": ("Preço acima da EMA", {"ema_period": (Window, 21)}, "filter"),
    "RSI_RANGE": (
        "Faixa RSI",
        {
            "rsi_period": (Window, 14),
            "rsi_min": number("40", "RSI mínimo", "0", "100"),
            "rsi_max": number("70", "RSI máximo", "0", "100"),
        },
        "filter",
    ),
    "ATR_EXIT": (
        "Saída trailing ATR",
        {
            **RISK,
            "atr_period": (Window, 14),
            "atr_multiple": number("2", "Trailing ATR", "0.1", "20"),
        },
        "exit",
    ),
}
FILTER_KINDS = {kind for kind, (_, _, role) in COMPONENT_FIELDS.items() if role == "filter"}
COMPONENT_RULES = {
    "RSI_CONFIRMATION": "Permite compras com RSI igual ou acima do limiar.",
    "GRID_REGIME": "Permite compras com ADX abaixo do limite; pode desativar permanentemente a grade da composição ao atingir o limite.",
    "RANKING_CONFIRMATION": "Permite compras quando BTC está no ranking líquido; requer universo externo.",
    "EMA_DIRECTION": "EMA curta acima da longa, fechamento acima da curta e candle de alta; saída abaixo da longa.",
    "ADX_CONFIRMATION": "Permite compras somente com ADX acima do limiar, após aquecimento ADX/ATR.",
    "BOLLINGER_RECOVERY": "Retorno à banda inferior após fechamento abaixo dela; saída na média.",
    "RSI_RECOVERY": "Permite compras no candle em que RSI cruza o limiar de recuperação.",
    "VOLUME_CONFIRMATION": "Permite compras com volume maior que a média anterior multiplicada pelo limiar.",
    "MACD_SIGNAL": "MACD12/26 cruza sinal9; saída abaixo do sinal ou na perda de força.",
    "EMA_CONFIRMATION": "Permite compras com fechamento acima da EMA.",
    "RSI_RANGE": "Permite compras com RSI dentro da faixa inclusiva.",
    "ATR_EXIT": "Vende ao fechar no trailing ATR anterior ou no stop percentual; atualiza o trailing após verificar a saída.",
}


def recipe_components(kind):
    # Publish fixed component options as well as the recipe's numeric parameters.
    # These options distinguish a recipe from the standalone component defaults.
    overrides = (
        {
            "GRID_TRADING": {"spacing_mode": "atr"},
            "GRID_REGIME": {"regime_action": "disable_grid"},
        }
        if kind == "GRID_ADX_ATR"
        else {}
    )
    return [
        {
            "strategy_id": item + "@1",
            "role": COMPONENT_FIELDS.get(item, (None, None, "signal"))[2],
            **({"parameter_overrides": overrides[item]} if item in overrides else {}),
        }
        for item in RECIPES.get(kind, ())
        if item != "GRID_ORDERS"
    ]
