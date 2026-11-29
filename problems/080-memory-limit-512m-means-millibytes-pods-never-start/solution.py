"""A memory limit written as "512m" passed review but pods never started.

In Kubernetes resource quantities, lowercase ``m`` means *milli* (1/1000),
so ``memory: 512m`` is 0.512 bytes, not 512 megabytes. The team's
pre-deploy linter lowercased suffixes and mapped "m" to MiB, so it reported
"512 MiB, OK", while the cluster tried to start containers with a
sub-byte limit and the runtime refused to create them.

The fix parses quantities exactly as Kubernetes does (case-sensitive
suffixes, decimal vs binary) and rejects memory values below a sane floor,
with a hint when the value looks like a mistyped "Mi".
"""
from __future__ import annotations

import re
from decimal import Decimal

MIB = 1024 * 1024
# Container runtimes refuse limits this small; nothing real fits anyway.
MIN_MEMORY_BYTES = 6 * MIB

# Suffixes are case-sensitive in Kubernetes: "m" is milli, "M" is mega.
DECIMAL_SUFFIXES: dict[str, Decimal] = {
    "n": Decimal("1e-9"), "u": Decimal("1e-6"), "m": Decimal("1e-3"), "": Decimal(1),
    "k": Decimal("1e3"), "M": Decimal("1e6"), "G": Decimal("1e9"),
    "T": Decimal("1e12"), "P": Decimal("1e15"), "E": Decimal("1e18"),
}
BINARY_SUFFIXES: dict[str, Decimal] = {
    "Ki": Decimal(2) ** 10, "Mi": Decimal(2) ** 20, "Gi": Decimal(2) ** 30,
    "Ti": Decimal(2) ** 40, "Pi": Decimal(2) ** 50, "Ei": Decimal(2) ** 60,
}
QUANTITY_PATTERN = re.compile(r"^([0-9]+(?:\.[0-9]+)?)([A-Za-z]*)$")


class InvalidQuantity(ValueError):
    pass


def naive_memory_bytes(quantity: str) -> int:
    """Original linter: case-insensitive, treats m/mi as MiB and g/gi as GiB."""
    match = QUANTITY_PATTERN.match(quantity.strip())
    if not match:
        raise InvalidQuantity(quantity)
    number = float(match.group(1))
    suffix = match.group(2).lower()
    multipliers = {"": 1, "k": 1024, "ki": 1024, "m": MIB, "mi": MIB,
                   "g": 1024 * MIB, "gi": 1024 * MIB}
    return int(number * multipliers[suffix])


def parse_quantity(quantity: str) -> Decimal:
    """Exact Kubernetes-style quantity value, in base units (bytes or cores)."""
    match = QUANTITY_PATTERN.match(quantity.strip())
    if not match:
        raise InvalidQuantity(f"not a quantity: {quantity!r}")
    number = Decimal(match.group(1))
    suffix = match.group(2)
    if suffix in BINARY_SUFFIXES:
        return number * BINARY_SUFFIXES[suffix]
    if suffix in DECIMAL_SUFFIXES:
        return number * DECIMAL_SUFFIXES[suffix]
    raise InvalidQuantity(f"unknown suffix {suffix!r} in {quantity!r}")


def memory_limit_bytes(quantity: str) -> int:
    """Parse a memory limit and reject values no container could run with."""
    value = parse_quantity(quantity)
    if value < MIN_MEMORY_BYTES:
        raise InvalidQuantity(explain_tiny_memory(quantity, value))
    # WHY: memory is a whole number of bytes; Kubernetes rounds up too.
    return int(value.to_integral_value(rounding="ROUND_CEILING"))


def explain_tiny_memory(quantity: str, value: Decimal) -> str:
    """Build an error message, pointing out the common m-vs-Mi typo."""
    message = f"memory {quantity!r} is only {value} bytes (minimum {MIN_MEMORY_BYTES})"
    if quantity.strip().endswith("m"):
        # WHY: "512m" almost always meant "512Mi"; say so to save a debug cycle.
        message += f"; lowercase 'm' means milli - did you mean {quantity.strip()[:-1]}Mi?"
    return message


def lint_container_memory(limits: dict[str, str]) -> list[str]:
    """Return one error line per container whose memory limit is invalid."""
    errors = []
    for container_name, quantity in sorted(limits.items()):
        try:
            memory_limit_bytes(quantity)
        except InvalidQuantity as error:
            errors.append(f"{container_name}: {error}")
    return errors
