"""Single versioned representation of a persisted secondary processing source."""

from dataclasses import dataclass
from typing import Any, Mapping

from pydantic import ValidationError

from candlelab.domain.errors import invalid
from candlelab.domain.secondary_signals import (
    CONTRACT,
    LEGACY_CONTRACT,
    PREVIOUS_CONTRACT,
    SecondarySignals,
)

EXECUTION_CONTRACT = "PRIMARY_NEXT_OPEN@1"


@dataclass(frozen=True)
class SecondarySnapshot:
    config: SecondarySignals
    content_hash: str
    contract: str = CONTRACT

    @classmethod
    def capture(cls, source: Mapping[str, Any], config: SecondarySignals) -> "SecondarySnapshot":
        snapshot = cls(config=config, content_hash=source["content_hash"])
        snapshot.validate_source(source)
        return snapshot

    @classmethod
    def from_policy(cls, policy: Mapping[str, Any]) -> "SecondarySnapshot":
        try:
            config = SecondarySignals.model_validate_json(policy["secondary_signals"])
            if (
                policy["secondary_contract"] not in (CONTRACT, PREVIOUS_CONTRACT, LEGACY_CONTRACT)
                or policy["secondary_dataset_id"] != config.dataset_id
                or policy["secondary_interval"] != config.interval
                or not isinstance(policy["secondary_content_hash"], str)
                or not policy["secondary_content_hash"]
            ):
                raise ValueError("Inconsistent secondary snapshot")
            return cls(
                config=config,
                content_hash=policy["secondary_content_hash"],
                contract=policy["secondary_contract"],
            )
        except (KeyError, TypeError, ValueError, ValidationError):
            raise invalid(
                "secondary_signals", "Snapshot secundário inválido ou incompatível."
            ) from None

    def policy_fields(self) -> dict[str, str]:
        return {
            "secondary_contract": self.contract,
            "secondary_signals": self.config.model_dump_json(),
            "secondary_dataset_id": self.config.dataset_id,
            "secondary_content_hash": self.content_hash,
            "secondary_interval": self.config.interval,
        }

    def validate_source(self, source: Mapping[str, Any]) -> None:
        if (
            source["id"] != self.config.dataset_id
            or source["content_hash"] != self.content_hash
            or source["interval"] != self.config.interval
        ):
            raise invalid(
                "secondary_signals", "A fonte secundária diverge do snapshot deste processamento."
            )
