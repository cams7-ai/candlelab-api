"""OKX books5 full snapshots (Spot quantities are in base currency)."""

from candlelab.domain.errors import AppError
from candlelab.domain.spot_observations import MAX_QUOTE_AGE_MS


def apply_book(state, row, received):
    def invalid():
        return AppError(
            "ARBITRAGE_INVALID_DATA", "Livro OKX inválido, atrasado ou fora de ordem.", status=502
        )

    try:
        if not isinstance(row.get("ts"), str) or not row["ts"].isdigit():
            raise invalid()
        stamp = int(row["ts"])
        seq = row.get("seqId", stamp)
        if type(seq) is not int or seq < 0 or abs(received - stamp) > MAX_QUOTE_AGE_MS:
            raise invalid()
        if max(received, stamp) < state.last_quote_received or (
            state.last_update_id is not None and seq < state.last_update_id
        ):
            return  # A full snapshot buffered before the REST bootstrap.
        bids, asks = row["bids"], row["asks"]
        if not 1 <= len(bids) <= 5 or not 1 <= len(asks) <= 5:
            raise invalid()
        if any(not isinstance(level, list) or len(level) != 4 for level in bids + asks):
            raise invalid()
        state.snapshot(
            {
                "lastUpdateId": seq,
                "bids": [level[:2] for level in bids],
                "asks": [level[:2] for level in asks],
            },
            max(received, stamp),
        )
        state.ticker(
            {
                "symbol": state.symbol,
                "bidPrice": bids[0][0],
                "bidQty": bids[0][1],
                "askPrice": asks[0][0],
                "askQty": asks[0][1],
            },
            max(received, stamp),
        )
    except (KeyError, TypeError, ValueError, IndexError):
        raise invalid() from None
