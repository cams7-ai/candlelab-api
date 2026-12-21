"""Read-only synthetic prediction acquisition for Machine Learning tutorial 12."""

import asyncio
import hashlib
import json
import re
from urllib.parse import urlencode, urlparse

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from candlelab.application.external_sources import publish
from candlelab.domain.auxiliary_sources import validate_auxiliary_sources
from candlelab.domain.errors import AppError
from candlelab.domain.external_sources import ExternalSourceRequest
from candlelab.domain.tutorial_data import rows_from_json

MAX_BYTES = 8 * 1024 * 1024


def bad(message="Previsões inválidas ou divergentes entre HTTP e WebSocket."):
    return AppError("MACHINE_LEARNING_INVALID_RESPONSE", message, status=502)


class MachineLearningProvider:
    def __init__(self, settings, store):
        self.settings, self.store = settings, store

    def endpoints(self):
        rest, ws = (
            self.settings.machine_learning_mock_rest_url,
            self.settings.machine_learning_mock_ws_url,
        )
        if (
            not rest
            or not ws
            or urlparse(rest).scheme not in ("http", "https")
            or urlparse(ws).scheme not in ("ws", "wss")
        ):
            raise AppError(
                "PROVIDER_NOT_CONFIGURED",
                "Configure CANDLELAB_MACHINE_LEARNING_MOCK_REST_URL e CANDLELAB_MACHINE_LEARNING_MOCK_WS_URL para o Mockoon Machine Learning 12.",
                status=503,
            )
        return rest.rstrip("/"), ws.rstrip("/")

    async def get(self, client, url, params=None):
        async with client.stream("GET", url, params=params) as response:
            if response.status_code != 200:
                raise AppError(
                    "MACHINE_LEARNING_PROVIDER_ERROR",
                    "O provedor de previsões rejeitou a consulta. Verifique o Mockoon Machine Learning 12.",
                    status=502,
                )
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    raise bad("A resposta de previsões excede 8 MiB.")
            return json.loads(body)

    def manifest(self, info):
        try:
            replay = info["replay"]
            times = replay["open_times_ms"]
            if (
                info["synthetic"] is not True
                or info["symbol"] != "BTCUSDT"
                or info["interval"] != "1h"
                or info["model_kind"] != "synthetic-not-trained"
                or replay["protocol"] != "ML_PREDICTIONS_REPLAY@1"
                or replay["fixture"] != "MACHINE_LEARNING_12"
                or not isinstance(replay["sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", replay["sha256"])
                or not isinstance(times, list)
                or len(times) != 66
                or any(
                    type(t) is not int or not 0 <= t <= 253402300799999 or t % 3600000
                    for t in times
                )
                or any(b - a != 3600000 for a, b in zip(times, times[1:]))
            ):
                raise bad("Manifesto Machine Learning 12 inválido.")
            return replay
        except (KeyError, TypeError, ValueError):
            raise bad("Manifesto Machine Learning 12 inválido.") from None

    async def replay_context(self):
        rest, _ = self.endpoints()
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.binance_timeout, follow_redirects=False
            ) as client:
                replay = self.manifest(await self.get(client, rest + "/v1/mock-info"))
            times = replay["open_times_ms"]
            return {
                "available": True,
                "synthetic": True,
                "symbol": "BTCUSDT",
                "interval": "1h",
                "fixture": "MACHINE_LEARNING_12",
                "candle_count": len(times),
                "first_open_time_ms": times[0],
                "last_open_time_ms": times[-1],
            }
        except AppError:
            raise
        except (httpx.HTTPError, OSError, TimeoutError):
            raise AppError(
                "MACHINE_LEARNING_PROVIDER_UNAVAILABLE",
                "Não foi possível consultar o período do replay Machine Learning 12.",
                status=503,
            ) from None
        except (KeyError, TypeError, ValueError):
            raise bad("Manifesto Machine Learning 12 inválido.") from None

    def predictions(self, payload, replay):
        try:
            if (
                payload["synthetic"] is not True
                or payload["symbol"] != "BTCUSDT"
                or payload["interval"] != "1h"
            ):
                raise bad()
            rows = payload["observations"]
            if (
                not isinstance(rows, list)
                or len(rows) != 66
                or any(
                    set(row) != {"open_time_ms", "probability", "trained_until_ms", "model_id"}
                    for row in rows
                )
            ):
                raise bad()
            if any(
                not isinstance(row["model_id"], str) or not row["model_id"].strip() for row in rows
            ):
                raise bad("Informe a identificação do modelo em todas as previsões.")
            validated = rows_from_json(json.dumps(rows), "MACHINE_LEARNING")
            if list(validated) != replay["open_times_ms"]:
                raise bad("As previsões devem cobrir todas as aberturas do replay.")
            encoded = json.dumps(rows, sort_keys=True, separators=(",", ":"))
            if hashlib.sha256(encoded.encode()).hexdigest() != replay["sha256"]:
                raise bad("As previsões não correspondem ao hash do replay.")
            return rows
        except AppError as error:
            if error.code == "VALIDATION_ERROR":
                raise bad() from None
            raise
        except (KeyError, TypeError, ValueError):
            raise bad() from None

    async def verify_ws(self, base, replay, rows):
        query = urlencode(
            {
                "symbol": "BTCUSDT",
                "interval": "1h",
                "replay": replay["fixture"],
                "sha256": replay["sha256"],
            }
        )
        async with asyncio.timeout(max(30, self.settings.binance_timeout)):
            async with connect(
                base + "/ws/btcusdt@predictions?" + query,
                additional_headers={"Content-Type": "application/json"},
                open_timeout=self.settings.binance_timeout,
                close_timeout=1,
                max_size=MAX_BYTES,
                proxy=None,
            ) as socket:
                for row in rows:
                    await socket.send(json.dumps({"open_time_ms": row["open_time_ms"]}))
                    event = json.loads(
                        await asyncio.wait_for(socket.recv(), self.settings.binance_timeout)
                    )
                    if (
                        event["event"] != "prediction"
                        or event["symbol"] != "BTCUSDT"
                        or event["interval"] != "1h"
                        or json.dumps(event["observation"], sort_keys=True)
                        != json.dumps(row, sort_keys=True)
                    ):
                        raise bad()

    async def acquire(self, dataset):
        if dataset["symbol"] != "BTCUSDT" or dataset["quote_asset"] != "USDT":
            raise AppError(
                "MACHINE_LEARNING_DATASET_INCOMPATIBLE",
                "O replay Machine Learning 12 exige sessão BTCUSDT em USDT.",
                status=422,
            )
        rest, ws = self.endpoints()
        required = [c.open_time_ms for c in self.store.candles(dataset["id"])]
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.binance_timeout, follow_redirects=False
            ) as client:
                replay = self.manifest(await self.get(client, rest + "/v1/mock-info"))
                if not required or not set(required).issubset(replay["open_times_ms"]):
                    raise AppError(
                        "MACHINE_LEARNING_COVERAGE_MISSING",
                        "O replay não cobre as aberturas da sessão. Use os candles Machine Learning 12 do tutorial ou importe previsões JSON.",
                        status=422,
                    )
                payload = await self.get(
                    client,
                    rest + "/v1/predictions",
                    {
                        "symbol": "BTCUSDT",
                        "interval": "1h",
                        "startTime": replay["open_times_ms"][0],
                        "endTime": replay["open_times_ms"][-1],
                        "limit": 1000,
                    },
                )
                rows = self.predictions(payload, replay)
                await self.verify_ws(ws, replay, rows)
                by_time = {row["open_time_ms"]: row for row in rows}
                raw = json.dumps([by_time[t] for t in required])
                validate_auxiliary_sources(
                    "MACHINE_LEARNING@1",
                    {"auxiliary_json": raw},
                    self.store.candles(dataset["id"]),
                    "BTCUSDT",
                )
                source = ExternalSourceRequest(
                    indicator_id="MACHINE_LEARNING@1",
                    symbol="BTCUSDT",
                    currency="USDT",
                    name="Demonstração — Mockoon Machine Learning 12",
                    source="MOCK_MACHINE_LEARNING@1 — HTTP/WebSocket",
                    snapshot_json=raw,
                )
                return publish(
                    self.store,
                    source,
                    {
                        "mode": "MOCKOON_MACHINE_LEARNING",
                        "dataset_id": dataset["id"],
                        "transports": ["HTTP", "WebSocket"],
                        "model_kind": "synthetic-not-trained",
                        "replay": {**replay, "clock": "simulated"},
                        "availability": "trained_until_ms < open_time_ms; synthetic metadata, not proof of training",
                    },
                )
        except AppError:
            raise
        except (httpx.HTTPError, WebSocketException, OSError, TimeoutError):
            raise AppError(
                "MACHINE_LEARNING_PROVIDER_UNAVAILABLE",
                "Não foi possível consultar HTTP/WebSocket do Mockoon Machine Learning 12.",
                status=503,
            ) from None
        except (KeyError, TypeError, ValueError, IndexError):
            raise bad() from None
