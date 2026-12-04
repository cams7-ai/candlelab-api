"""Fixed-context factories for newly versioned Decimal indicator nodes."""

from decimal import localcontext
from candlelab.domain.numbers import INDICATOR_CONTEXT


def decimal_factory(constructor):
    def create(parameters):
        with localcontext(INDICATOR_CONTEXT):
            return constructor(parameters)

    return create
