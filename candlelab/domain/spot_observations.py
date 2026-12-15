"""Causal Spot observations: received data only, a fixed 60s flow window, no forward fill."""

from collections import deque
from decimal import Decimal, localcontext

from candlelab.domain.errors import AppError
from candlelab.domain.numbers import decimal_input, wire

METHOD = "SPOT_TOP_BOOK_FLOW60S@1"
FLOW_WINDOW_MS = 60_000
MAX_QUOTE_AGE_MS = 2_000


def bad(message):
    return AppError("SPOT_INVALID_DATA", message, status=502)


def integer(value):
    if type(value) is not int or value < 0:
        raise bad("Identificador ou timestamp Spot inválido.")
    return value


def positive(value):
    number = decimal_input(value)
    if number <= 0:
        raise bad("Preço ou quantidade Spot deve ser positivo.")
    return number


class SpotState:
    def __init__(self, symbol, connected_at_ms):
        self.symbol = symbol
        self.connected_at_ms = connected_at_ms
        self.last_update_id = None
        self.bids, self.asks = {}, {}
        self.quotes = deque(maxlen=20000)
        self.tickers = deque(maxlen=20000)
        self.trades = deque()
        self.last_trade_id = None
        self.last_trade_time = None
        self.last_quote_received = -1

    def ticker(self, row, received_at):
        if row.get("symbol", row.get("s")) != self.symbol:
            raise bad("Símbolo incorreto no bookTicker.")
        bid, ask = (
            positive(row.get("bidPrice", row.get("b"))),
            positive(row.get("askPrice", row.get("a"))),
        )
        positive(row.get("bidQty", row.get("B")))
        positive(row.get("askQty", row.get("A")))
        if bid > ask:
            raise bad("bookTicker cruzado.")
        self.tickers.append(received_at)

    def levels(self, rows, book):
        if not isinstance(rows, list):
            raise bad("Níveis do livro inválidos.")
        for row in rows:
            if not isinstance(row, list) or len(row) != 2:
                raise bad("Nível do livro inválido.")
            price = positive(row[0])
            quantity = decimal_input(row[1])
            if quantity < 0:
                raise bad("Quantidade negativa no livro.")
            if quantity == 0:
                book.pop(price, None)
            else:
                book[price] = quantity
        if len(book) > 20000:
            raise bad("Livro excedeu o limite de níveis; ressincronize.")

    def snapshot(self, row, received_at):
        self.last_update_id = integer(row.get("lastUpdateId"))
        self.bids, self.asks = {}, {}
        self.levels(row.get("bids"), self.bids)
        self.levels(row.get("asks"), self.asks)
        self.quote(received_at)

    def depth(self, row, received_at):
        if row.get("e") != "depthUpdate" or row.get("s") != self.symbol:
            raise bad("Evento de depth inválido.")
        first, last = integer(row.get("U")), integer(row.get("u"))
        event_time = integer(row.get("E"))
        if first > last or event_time > received_at + MAX_QUOTE_AGE_MS:
            raise bad("Intervalo ou relógio do depth inválido.")
        if last <= self.last_update_id:
            return
        if first > self.last_update_id + 1:
            raise AppError(
                "SPOT_SEQUENCE_GAP",
                "Lacuna no livro Spot; a coleta será ressincronizada.",
                status=502,
            )
        self.levels(row.get("b"), self.bids)
        self.levels(row.get("a"), self.asks)
        self.last_update_id = last
        self.quote(max(received_at, event_time, self.last_quote_received))

    def quote(self, received_at):
        if not self.bids or not self.asks:
            raise bad("Livro sem liquidez nos dois lados.")
        bid, ask = max(self.bids), min(self.asks)
        if bid > ask:
            raise bad("Livro cruzado; ressincronize.")
        if received_at < self.last_quote_received:
            raise bad("Relógio de observação do livro retrocedeu.")
        self.last_quote_received = received_at
        self.quotes.append(
            (received_at, bid, ask, min(self.bids[bid], self.asks[ask]), self.last_update_id)
        )

    def trade(self, row, received_at, stream=False):
        if stream and (row.get("e") != "aggTrade" or row.get("s") != self.symbol):
            raise bad("Evento de negócio inválido.")
        trade_id, stamp = integer(row.get("a")), integer(row.get("T"))
        first, last = integer(row.get("f")), integer(row.get("l"))
        if first > last or type(row.get("m")) is not bool or stamp > received_at + MAX_QUOTE_AGE_MS:
            raise bad("Negócio ou relógio Spot inválido.")
        positive(row.get("p"))
        quantity = positive(row.get("q"))
        if self.last_trade_id is not None:
            if trade_id <= self.last_trade_id:
                return
            if trade_id != self.last_trade_id + 1:
                raise AppError(
                    "SPOT_SEQUENCE_GAP", "Lacuna nos negócios Spot; ressincronize.", status=502
                )
            if stamp < self.last_trade_time:
                raise bad("Negócios fora de ordem temporal.")
        self.last_trade_id, self.last_trade_time = trade_id, stamp
        self.trades.append((stamp, received_at, quantity, row["m"], trade_id))
        while self.trades and self.trades[0][0] < received_at - FLOW_WINDOW_MS * 2:
            self.trades.popleft()
        if len(self.trades) > 250000:
            raise bad("Janela de negócios excedeu o limite; reduza a carga da coleta.")

    def observation(self, opening):
        if opening - self.connected_at_ms < FLOW_WINDOW_MS:
            return None
        quote = next((q for q in reversed(self.quotes) if q[0] <= opening), None)
        ticker = next((t for t in reversed(self.tickers) if t <= opening), None)
        if (
            quote is None
            or opening - quote[0] > MAX_QUOTE_AGE_MS
            or ticker is None
            or opening - ticker > MAX_QUOTE_AGE_MS
        ):
            return None
        available = [
            t for t in self.trades if opening - FLOW_WINDOW_MS <= t[0] < opening and t[1] <= opening
        ]
        with localcontext() as context:
            context.prec = 50
            buy = sum((t[2] for t in available if not t[3]), Decimal(0))
            sell = sum((t[2] for t in available if t[3]), Decimal(0))
            flow = ((buy - sell) / (buy + sell) if buy + sell else Decimal(0)).quantize(
                Decimal("0.000000000001")
            )
        return {
            "row": {
                "open_time_ms": opening,
                "bid": wire(quote[1]),
                "ask": wire(quote[2]),
                "flow": wire(flow),
                "capacity_base": wire(quote[3]),
            },
            "evidence": {
                "method": METHOD,
                "quote_observed_at_ms": quote[0],
                "book_update_id": quote[4],
                "flow_window_start_ms": opening - FLOW_WINDOW_MS,
                "buy_quantity": wire(buy),
                "sell_quantity": wire(sell),
                "trade_count": len(available),
                "last_trade_id": available[-1][4] if available else None,
            },
        }
