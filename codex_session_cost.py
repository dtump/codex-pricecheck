#!/usr/bin/env python3
"""Estimate API-equivalent cost from Codex CLI session JSONL files.

The script reads only the session's metadata and token counters.  It does not
send data anywhere.  Prices are USD per one million tokens; update PRICES when
OpenAI changes the API rate card.
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path


# input, cached input, output — USD per 1M tokens (checked 2026-12-27).
# Sources: https://developers.openai.com/api/docs/pricing,
# https://developers.openai.com/api/docs/deprecations, and the per-model pages
# under https://developers.openai.com/api/docs/models/ (including
# gpt-6.3-astra, gpt-6.2-sol, gpt-6.1-terra, gpt-6-astra, gpt-6.1-sol,
# gpt-6-sol, gpt-6-luna, gpt-5.6-sol, gpt-5.6-terra, gpt-5.6-luna, gpt-5.5,
# gpt-5.4, gpt-5.2, and gpt-4.1). These are current standard short-context
# public API prices; long-context (>272K), batch/flex, and fast tiers are not
# modeled, and these are not historical invoice prices. Pro models do not
# offer a cached input discount, so their cached rate equals the input rate.
PRICES = {
    "gpt-6.3-astra": (8.00, 0.40, 40.00),
    "gpt-6.2-sol": (2.00, 0.10, 10.00),
    "gpt-6.1-terra": (1.00, 0.05, 5.00),
    "gpt-6.2-astra": (8.00, 0.40, 40.00),
    "gpt-6-astra": (10.00, 1.00, 50.00),
    "gpt-6.1-sol": (2.00, 0.10, 10.00),
    "gpt-6-sol": (2.00, 0.20, 10.00),
    "gpt-6-luna": (0.10, 0.01, 0.50),
    "gpt-5.6-sol": (5.00, 0.50, 30.00),
    "gpt-5.6-terra": (2.00, 0.20, 12.00),
    "gpt-5.6-luna": (0.20, 0.02, 1.20),
    "gpt-5.5": (5.00, 0.50, 30.00),
    "gpt-5.5-pro": (30.00, 30.00, 180.00),
    "gpt-5.4": (2.50, 0.25, 15.00),
    "gpt-5.4-pro": (30.00, 30.00, 180.00),
    "gpt-5.4-mini": (0.75, 0.075, 4.50),
    "gpt-5.4-nano": (0.20, 0.02, 1.25),
    "gpt-5.3-codex": (1.75, 0.175, 14.00),
    "gpt-5.2-pro": (21.00, 21.00, 168.00),
    "gpt-5.2-codex": (1.75, 0.175, 14.00),
    "gpt-5.2": (1.75, 0.175, 14.00),
    "gpt-5.1-codex-mini": (0.25, 0.025, 2.00),
    "gpt-5.1-codex": (1.25, 0.125, 10.00),
    "gpt-5.1": (1.25, 0.125, 10.00),
    "gpt-5-codex": (1.25, 0.125, 10.00),
    "gpt-5-mini": (0.25, 0.025, 2.00),
    "gpt-5": (1.25, 0.125, 10.00),
    "codex-mini-latest": (1.50, 0.375, 6.00),
    "gpt-4.1-mini": (0.40, 0.10, 1.60),
    "gpt-4.1-nano": (0.10, 0.025, 0.40),
    "gpt-4.1": (2.00, 0.50, 8.00),
    "gpt-4o": (2.50, 1.25, 10.00),
    "gpt-4o-mini": (0.15, 0.075, 0.60),
    "gpt-6.2-cyber": (40.00, 2.00, 200.00),
    "gpt-6-cyber": (20.00, 2.00, 100.00),
    "gpt-5.6-cyber": (12.50, 1.25, 75.00),
    "gpt-5.5-cyber-preview": (12.50, 1.25, 75.00),
    "gpt-6-rosalind": (10.00, 1.00, 50.00),
    "gpt-rosalind-research": (5.00, 0.50, 25.00),
    "gpt-rosalind-discovery": (5.00, 0.50, 25.00),
    "gpt-6.3-astra-law": (8.00, 0.40, 40.00),
    "gpt-6.2-astra-law": (8.00, 0.40, 40.00),
    "gpt-6-astra-law": (10.00, 1.00, 50.00),
    "gpt-6.3-astra-healthcare": (8.00, 0.40, 40.00),
    "gpt-6.2-astra-healthcare": (8.00, 0.40, 40.00),
    "gpt-6.2-sol-healthcare": (2.00, 0.10, 10.00),
    "gpt-6-astra-healthcare": (10.00, 1.00, 50.00),
    "gpt-6.1-sol-healthcare": (2.00, 0.10, 10.00),
    "gpt-6.1-terra-healthcare": (1.00, 0.05, 5.00),
    "gpt-6-luna-healthcare": (0.10, 0.01, 0.50),
    "chat-latest": (5.00, 0.50, 30.00),
    "gpt-5-search-api": (1.25, 0.125, 10.00),
}

# Models OpenAI lists as shut down or deprecated (checked 2026-12-27). Pricing
# is retained so historical session logs can still be estimated. Shut down:
# gpt-5.2-codex, gpt-5.1-codex-mini, gpt-5.1-codex, gpt-5-codex, gpt-5-mini,
# gpt-5, codex-mini-latest, gpt-4.1-nano. Deprecated with announced shutdown
# dates: gpt-5.3-codex, gpt-5.1, gpt-5.4-nano (2027-04-01); gpt-4.1,
# gpt-4.1-mini, gpt-4o, gpt-4o-mini (2027-01-14); gpt-5.5-cyber-preview
# (2027-02-01).
DEPRECATED = {
    "gpt-5.2-codex",
    "gpt-5.1-codex-mini",
    "gpt-5.1-codex",
    "gpt-5-codex",
    "gpt-5-mini",
    "gpt-5",
    "codex-mini-latest",
    "gpt-4.1-nano",
    "gpt-5.3-codex",
    "gpt-5.1",
    "gpt-5.4-nano",
    "gpt-4.1",
    "gpt-4.1-mini",
    "gpt-4o",
    "gpt-4o-mini",
    "gpt-5.5-cyber-preview",
}


def get_model(record):
    payload = record.get("payload", {})
    if record.get("type") == "turn_context":
        return payload.get("model")
    if record.get("type") == "event_msg" and payload.get("type") == "thread_settings_applied":
        return payload.get("thread_settings", {}).get("model")
    return None


def canonical_model(model):
    """Match a model, including dated API snapshot names, to a known model."""
    for known_model in sorted(PRICES, key=len, reverse=True):
        if model == known_model or model.startswith(f"{known_model}-"):
            return known_model
    return None


def pricing_for(model):
    """Return prices for a model, including dated API snapshot names."""
    known_model = canonical_model(model)
    return PRICES[known_model] if known_model else None


def is_deprecated(model):
    return canonical_model(model) in DEPRECATED


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "path",
        type=Path,
        help="A rollout-*.jsonl file, or a directory to scan recursively",
    )
    parser.add_argument(
        "--sort",
        nargs="?",
        choices=("pricing", "filename", "input", "cached", "output", "model"),
        const="pricing",
        default=None,
        help="Sort by a column; use without a column for pricing, highest first",
    )
    parser.add_argument(
        "--ascending",
        action="store_true",
        help="Sort the selected column low-to-high / A-to-Z",
    )
    args = parser.parse_args()

    if args.path.is_file():
        files = [args.path]
    elif args.path.is_dir():
        files = sorted(args.path.rglob("*.jsonl"))
    else:
        parser.error(f"not a file or directory: {args.path}")

    rows = []
    unknown_events = 0
    grand_tokens = defaultdict(int)
    grand_total = 0.0

    for path in files:
        model = None
        totals = defaultdict(lambda: defaultdict(int))

        with path.open() as session:
            for line in session:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue

                model = get_model(record) or model
                payload = record.get("payload", {})
                if record.get("type") != "event_msg" or payload.get("type") != "token_count":
                    continue

                # last_token_usage is the incremental usage for this completed call.
                # Some status-only token events have ``info: null``.
                usage = (payload.get("info") or {}).get("last_token_usage", {})
                if not usage:
                    continue
                if not model:
                    unknown_events += 1
                    continue
                # Codex's input_tokens includes cached_input_tokens.  Bill only
                # the remainder at the normal input rate; the cached portion has
                # its own lower rate.
                cached = usage.get("cached_input_tokens", 0)
                totals[model]["input"] += max(0, usage.get("input_tokens", 0) - cached)
                totals[model]["cached"] += cached
                totals[model]["output"] += usage.get("output_tokens", 0)

        for used_model, tokens in sorted(totals.items()):
            prices = pricing_for(used_model)
            cost = None if not prices else sum(
                tokens[k] * price / 1_000_000
                for k, price in zip(("input", "cached", "output"), prices)
            )
            rows.append((path.name, tokens["input"], tokens["cached"], tokens["output"], used_model, cost))
            for key in ("input", "cached", "output"):
                grand_tokens[key] += tokens[key]
            if cost is not None:
                grand_total += cost

    if args.sort:
        sort_columns = {"filename": 0, "input": 1, "cached": 2, "output": 3, "model": 4, "pricing": 5}
        column = sort_columns[args.sort]
        if args.sort == "pricing":
            # Keep models whose price is not configured at the bottom.
            rows.sort(
                key=lambda row: (row[5] is None, (row[5] or 0) if args.ascending else -(row[5] or 0))
            )
        else:
            rows.sort(key=lambda row: row[column], reverse=not args.ascending)

    headers = ("filename", "input", "cached", "output", "model", "pricing")
    display_rows = [
        (
            filename,
            f"{input_tokens:,}",
            f"{cached:,}",
            f"{output:,}",
            f"{model} (deprecated)" if is_deprecated(model) else model,
            "unknown" if cost is None else f"${cost:.4f}",
        )
        for filename, input_tokens, cached, output, model, cost in rows
    ]
    total_row = (
        "TOTAL",
        f"{grand_tokens['input']:,}",
        f"{grand_tokens['cached']:,}",
        f"{grand_tokens['output']:,}",
        "",
        f"${grand_total:.4f}",
    )
    widths = [len(header) for header in headers]
    # Include the total when sizing columns: monthly/yearly totals can be
    # wider than any individual session total.
    for row in [*display_rows, total_row]:
        widths = [max(width, len(value)) for width, value in zip(widths, row)]

    # The standard library has no table renderer.  Keep this dependency-free,
    # but right-align token counts and prices like a normal numeric table.
    numeric_columns = {1, 2, 3, 5}

    def print_row(row, *, header=False):
        cells = []
        for index, (value, width) in enumerate(zip(row, widths)):
            cells.append(value.rjust(width) if index in numeric_columns and not header else value.ljust(width))
        print("  ".join(cells))

    print_row(headers, header=True)
    print_row(tuple("-" * width for width in widths))
    for row in display_rows:
        print_row(row)

    print_row(tuple("-" * width for width in widths))
    print_row(total_row)

    if unknown_events:
        print(f"Warning: {unknown_events} token event(s) had no preceding model metadata.")


if __name__ == "__main__":
    main()
