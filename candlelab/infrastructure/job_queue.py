"""Notificações limitadas; tarefas e posse continuam persistidas no MongoDB."""

import logging
import time

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

logger = logging.getLogger(__name__)


class JobQueue:
    def __init__(self, settings, client=None):
        self.settings = settings
        self.key = f"candlelab:{settings.mongo_database}:jobs:v1"
        self.client = client
        if self.client is None and settings.queue_redis_url:
            self.client = Redis.from_url(
                settings.queue_redis_url,
                socket_connect_timeout=0.2,
                socket_timeout=2,
                retry=Retry(NoBackoff(), 0),
                decode_responses=True,
            )
        self.unavailable = False

    def _failed(self):
        if not self.unavailable:
            logger.warning("Fila Redis indisponível; tarefas serão recuperadas pelo MongoDB.")
        self.unavailable = True

    def notify(self, run_id):
        if self.client is None:
            return
        try:
            # O limite evita acumulação ilimitada de avisos quando os workers estão parados.
            with self.client.pipeline() as pipe:
                pipe.lpush(self.key, run_id)
                pipe.ltrim(self.key, 0, 999)
                pipe.execute()
            self.unavailable = False
        except RedisError:
            self._failed()

    def wait(self, stop):
        if self.client is None:
            stop.wait(self.settings.poll_seconds)
            return
        deadline = time.monotonic() + self.settings.queue_reconcile_seconds
        try:
            while not stop.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return
                # Chamadas curtas permitem encerrar rapidamente com SIGTERM/SIGINT.
                value = self.client.blpop(self.key, timeout=min(1, remaining))
                self.unavailable = False
                if value is not None:
                    return
        except RedisError:
            self._failed()
            stop.wait(self.settings.poll_seconds)

    def close(self):
        if self.client is not None:
            self.client.close()
