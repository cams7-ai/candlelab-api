"""Cache de análises puras e completas; nenhuma carteira ou estado de estratégia."""

import hashlib
import json
import logging
import sys
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from importlib.metadata import version

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from candlelab.infrastructure.store import digest
from candlelab.schemas import IndicatorPoint
from candlelab.domain.numbers import NUMERIC_POLICY

logger = logging.getLogger(__name__)


class AnalysisResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: None
    indicators: list[IndicatorPoint] = Field(min_length=1)
    events: list[Any] = Field(max_length=0)
    equity: list[Any] = Field(max_length=0)
    ledger: list[Any] = Field(max_length=0)
    evaluations: list[Any] = Field(max_length=0)
    diagnostics: list[str]
    numeric_policy: Literal[NUMERIC_POLICY]


@lru_cache(maxsize=1)
def calculation_version():
    root = Path(__file__).resolve().parents[1]
    hashed = hashlib.sha256(sys.version.encode())
    for package in ("pydantic", "astronomy-engine"):
        hashed.update(f"{package}:{version(package)}".encode())
    for path in sorted((root / "domain").rglob("*.py")):
        hashed.update(str(path.relative_to(root)).encode() + b"\0" + path.read_bytes())
    lock = root.parent / "requirements.lock"
    if lock.exists():
        hashed.update(lock.read_bytes())
    return hashed.hexdigest()


class AnalysisCache:
    def __init__(self, settings, client=None):
        self.settings = settings
        self.client = client
        self.retry_after = 0
        if self.client is None and settings.analysis_cache_enabled:
            self.client = Redis.from_url(
                settings.redis_url,
                socket_connect_timeout=0.2,
                socket_timeout=0.2,
                decode_responses=True,
                retry=Retry(NoBackoff(), 0),
            )

    def key(self, job, dataset):
        return "analysis:v1:" + digest(
            {
                "code": calculation_version(),
                "content_hash": dataset["content_hash"],
                "symbol": dataset["symbol"],
                "interval": dataset["interval"],
                "parameters": job["parameters"],
                "policy": job["policy"],
            }
        )

    def get(self, key, candle_count):
        if self.client is None or time.monotonic() < self.retry_after:
            return None
        try:
            value = self.client.get(key)
            if not value or len(value.encode()) > self.settings.analysis_cache_max_bytes:
                return None
            result = AnalysisResult.model_validate_json(value)
            if len(result.indicators) != candle_count:
                return None
            return result.model_dump()
        except RedisError:
            self.retry_after = time.monotonic() + 5
            logger.debug("Cache de análise indisponível; calculando normalmente.")
        except (ValidationError, ValueError, TypeError):
            logger.debug("Cache de análise inválido; calculando normalmente.")
        return None

    def put(self, key, result):
        if self.client is None or time.monotonic() < self.retry_after:
            return
        payload = bytearray()
        for chunk in json.JSONEncoder(separators=(",", ":")).iterencode(result):
            encoded = chunk.encode()
            if len(payload) + len(encoded) > self.settings.analysis_cache_max_bytes:
                return
            payload.extend(encoded)
        try:
            self.client.setex(key, self.settings.cache_ttl, bytes(payload))
        except RedisError:
            self.retry_after = time.monotonic() + 5
            logger.debug("Cache de análise indisponível; resultado permanece no MongoDB.")

    def close(self):
        if self.client is not None:
            self.client.close()
