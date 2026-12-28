"""Generate local synthetic AP/AR JSON documents; no sample amounts are committed."""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import Any


def _amount(cents: int) -> str:
    whole, fraction = divmod(cents, 100)
    return f"{whole}.{fraction:02d}"


def generate(seed: str | None = None) -> dict[str, dict[str, Any]]:
    rng = random.Random(seed)

    def amount(*, trailing_zero: bool = False) -> str:
        # Use independently generated positive integer cents. The first invoice line
        # has a trailing decimal zero so replay normalization can be tested.
        cents = rng.randrange(1, 1 << 16)
        if trailing_zero:
            cents = (cents // 10 + 1) * 10
        return _amount(cents)

    return {
        "invoice": {
            "source_id": "AR-0007", "kind": "invoice", "counterparty": "Cedar Example Co.",
            "document_date": "2026-01-05", "due_date": "2026-02-04", "currency": "USD",
            "lines": [{"description": "Subscription service", "amount": amount(trailing_zero=True)},
                      {"description": "Onboarding service", "amount": amount()}],
        },
        "bill": {
            "source_id": "AP-0012", "kind": "bill", "counterparty": "Northwind Example Supply",
            "document_date": "2026-01-07", "due_date": "2026-01-31", "currency": "USD",
            "lines": [{"description": "Office supplies", "amount": amount()},
                      {"description": "Delivery", "amount": amount()}],
        },
    }


def write_examples(directory: Path, *, seed: str | None = None) -> dict[str, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    written = {}
    for name, doc in generate(seed).items():
        destination = directory / f"{name}.json"
        # No accidental overwrite of even locally generated data.
        with destination.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(doc, indent=2) + "\n")
        written[name] = destination
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="New local output directory")
    parser.add_argument("--seed", help="Optional repeatable generator seed")
    args = parser.parse_args()
    try:
        paths = write_examples(args.out, seed=args.seed)
    except OSError as exc:
        parser.exit(2, f"Error: {exc}\n")
    print(json.dumps({name: str(path) for name, path in paths.items()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
