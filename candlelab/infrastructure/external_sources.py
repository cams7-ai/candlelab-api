"""Read-only providers for external observations. No trading endpoints."""

import json

import httpx
from pydantic import ValidationError

from candlelab.domain.candles import INTERVALS
from candlelab.domain.errors import AppError, invalid
from candlelab.domain.external_sources import ExternalSourceRequest
from candlelab.domain.indicators.external_snapshots import OpenInterestRow
from candlelab.infrastructure.binance import BinanceClient

OI_URL = "https://fapi.binance.com/futures/data/openInterestHist"


class ExternalProviders(BinanceClient):
    def open_interest(self, request):
        replay = request.mode == "replay"
        url = OI_URL
        if replay:
            url = self.settings.open_interest_replay_url
            if not url or not url.startswith(("http://", "https://")):
                raise AppError(
                    "PROVIDER_NOT_CONFIGURED",
                    "Configure CANDLELAB_OPEN_INTEREST_REPLAY_URL com o endpoint da reprodução histórica.",
                    status=503,
                )
            if request.period != "1h" or request.symbol != "BTCUSDT":
                raise invalid(
                    "period",
                    "A reprodução da ficha 074 aceita somente BTCUSDT e intervalo 1h.",
                )
        cutoff = self.now()
        if not replay and (
            request.start_time_ms < cutoff - 30 * 86400000 or request.end_time_ms > cutoff
        ):
            raise invalid(
                "period",
                "A busca de Open Interest aceita somente os últimos 30 dias, até agora. Para períodos anteriores, importe um JSON histórico.",
            )
        query = {
            "symbol": request.symbol,
            "period": request.period,
            "limit": 500,
            "startTime": request.start_time_ms,
            "endTime": request.end_time_ms,
        }
        rows = []
        while True:
            try:
                page = self.page(query, url=url)
            except AppError as error:
                if not replay:
                    raise
                raise AppError(
                    "REPLAY_PROVIDER_ERROR",
                    "Não foi possível consultar a fonte de demonstração. Verifique o serviço de reprodução histórica.",
                    status=error.status,
                ) from None
            if not page:
                break
            if len(page) > 500:
                raise AppError(
                    "PROVIDER_INVALID_RESPONSE",
                    "Página de Open Interest excede o limite.",
                    status=502,
                )
            try:
                normalized = []
                for item in page:
                    if item["symbol"] != request.symbol:
                        raise ValueError("wrong symbol")
                    row = OpenInterestRow(
                        observed_at_ms=item["timestamp"],
                        quantity=item["sumOpenInterest"],
                        value_usdt=item["sumOpenInterestValue"],
                    )
                    if not query["startTime"] <= row.observed_at_ms <= request.end_time_ms:
                        raise ValueError("out of range")
                    if normalized and normalized[-1]["observed_at_ms"] >= row.observed_at_ms:
                        raise ValueError("unordered page")
                    normalized.append(row.model_dump())
            except (KeyError, TypeError, ValueError, ValidationError):
                raise AppError(
                    "PROVIDER_INVALID_RESPONSE",
                    "Observações de Open Interest inválidas.",
                    status=502,
                ) from None
            rows.extend(normalized)
            if len(rows) > 100000:
                raise invalid("period", "Limite de 100000 observações excedido.")
            following = rows[-1]["observed_at_ms"] + 1
            if following > request.end_time_ms or len(page) < 500:
                break
            query["startTime"] = following
        if not rows:
            raise invalid(
                "period",
                "Período sem observações de Open Interest. Importe um JSON histórico ou selecione outro período.",
            )
        return ExternalSourceRequest(
            indicator_id="OPEN_INTEREST@1",
            symbol=request.symbol,
            name=(
                f"Demonstração — reprodução histórica 074 · {request.symbol}"
                if replay
                else f"Open Interest {request.symbol} · {request.period}"
            ),
            source=(
                "MOCK_OPEN_INTEREST@1 — reprodução histórica ficha 074"
                if replay
                else "Binance USD-M Futures — Open Interest Statistics"
            ),
            snapshot_json=json.dumps(rows),
        )

    def analyst_mock(self, dataset, currency):
        url = self.settings.analyst_mock_url
        if not url:
            raise AppError(
                "PROVIDER_NOT_CONFIGURED",
                "Configure CANDLELAB_ANALYST_MOCK_URL com a rota da fonte de demonstração.",
                status=503,
            )
        params = {
            "symbol": dataset["symbol"],
            "currency": currency,
            "published_at_ms": dataset["first_open_time_ms"],
            "horizon_end_ms": dataset["last_open_time_ms"] + 366 * 86400000,
        }
        try:
            with self.client.stream("GET", url, params=params) as response:
                if response.status_code != 200:
                    raise AppError(
                        "PROVIDER_RESPONSE_ERROR",
                        "A fonte de demonstração rejeitou a consulta.",
                        status=502,
                    )
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > 8 * 1024 * 1024:
                        raise AppError(
                            "PROVIDER_INVALID_RESPONSE",
                            "Resposta da fonte de demonstração excede 8 MiB.",
                            status=502,
                        )
            rows = json.loads(data)
            # The mock route must never be presented as actual analyst consensus.
            for row in rows:
                row["provider"] = "MOCK — " + str(row.get("provider", "analistas fictícios"))[:180]
            return ExternalSourceRequest(
                indicator_id="ANALYST_PRICE_TARGET@1",
                symbol=dataset["symbol"],
                currency=currency,
                name=f"Demonstração — consenso de analistas de {dataset['symbol']}",
                source="MOCK_PRICE_TARGET@1 — demonstração, sem consenso real",
                snapshot_json=json.dumps(rows),
            )
        except httpx.RequestError:
            raise AppError(
                "PROVIDER_UNAVAILABLE",
                "Fonte de demonstração indisponível. Inicie o serviço de demonstração e tente novamente.",
                status=503,
            ) from None
        except (ValueError, KeyError, TypeError, ValidationError):
            raise AppError(
                "PROVIDER_INVALID_RESPONSE",
                "Consenso simulado retornado pela fonte de demonstração é inválido.",
                status=502,
            ) from None

    def open_interest_mock(self, dataset):
        url = self.settings.open_interest_mock_url
        if not url:
            raise AppError(
                "PROVIDER_NOT_CONFIGURED",
                "Configure CANDLELAB_OPEN_INTEREST_MOCK_URL com a rota da fonte de demonstração de Open Interest.",
                status=503,
            )
        if dataset["candle_count"] > 100000:
            raise invalid(
                "dataset",
                "A fonte de demonstração aceita sessões com até 100000 candles.",
            )
        params = {
            "symbol": dataset["symbol"],
            "start_time_ms": dataset["first_open_time_ms"],
            "end_time_ms": dataset["last_open_time_ms"],
            "interval_ms": INTERVALS[dataset["interval"]],
            "count": dataset["candle_count"],
        }
        try:
            with self.client.stream("GET", url, params=params) as response:
                if response.status_code != 200:
                    raise AppError(
                        "PROVIDER_RESPONSE_ERROR",
                        "A fonte de demonstração de Open Interest rejeitou a consulta.",
                        status=502,
                    )
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > 8 * 1024 * 1024:
                        raise AppError(
                            "PROVIDER_INVALID_RESPONSE",
                            "Resposta da fonte de demonstração excede 8 MiB.",
                            status=502,
                        )
            normalized = ExternalSourceRequest(
                indicator_id="OPEN_INTEREST@1",
                symbol=dataset["symbol"],
                name=f"Demonstração — Open Interest de {dataset['symbol']}",
                source="MOCK_OPEN_INTEREST@1 — fonte de demonstração",
                snapshot_json=data.decode("utf-8"),
            )
            rows = json.loads(normalized.snapshot_json)
            if any(
                not params["start_time_ms"] <= row["observed_at_ms"] <= params["end_time_ms"]
                for row in rows
            ):
                raise ValueError("Observação fora do período da sessão.")
            return normalized
        except httpx.RequestError:
            raise AppError(
                "PROVIDER_UNAVAILABLE",
                "Fonte de demonstração indisponível. Inicie o serviço de demonstração de Open Interest e tente novamente.",
                status=503,
            ) from None
        except (ValueError, TypeError, KeyError, ValidationError):
            raise AppError(
                "PROVIDER_INVALID_RESPONSE",
                "Observações retornadas pela fonte de demonstração são inválidas.",
                status=502,
            ) from None

    def scalping_mock(self, dataset):
        url = self.settings.scalping_mock_url
        if not url:
            raise AppError(
                "PROVIDER_NOT_CONFIGURED",
                "Configure CANDLELAB_SCALPING_MOCK_URL com a rota de demonstração de Scalping.",
                status=503,
            )
        if dataset["symbol"] != "BTCUSDT" or dataset["interval"] != "1h":
            raise invalid(
                "dataset_id",
                "A demonstração Scalping 07 exige BTCUSDT/1h e os candles do tutorial.",
            )
        try:
            with self.client.stream("GET", url) as response:
                if response.status_code != 200:
                    raise AppError(
                        "PROVIDER_RESPONSE_ERROR",
                        "A fonte de demonstração rejeitou a consulta.",
                        status=502,
                    )
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > 8 * 1024 * 1024:
                        raise ValueError("Resposta excede 8 MiB.")
            return ExternalSourceRequest(
                indicator_id="SCALPING@1",
                symbol="BTCUSDT",
                currency="USDT",
                name="Demonstração — Scalping 07 · dados sintéticos",
                source="MOCK_SCALPING@1 — tutorial 07, dados sintéticos",
                snapshot_json=data.decode("utf-8"),
            )
        except httpx.RequestError:
            raise AppError(
                "PROVIDER_UNAVAILABLE",
                "Fonte de demonstração indisponível. Inicie o Mockoon e tente novamente.",
                status=503,
            ) from None
        except (ValueError, TypeError, ValidationError):
            raise AppError(
                "PROVIDER_INVALID_RESPONSE",
                "Observações de Scalping inválidas na demonstração.",
                status=502,
            ) from None
