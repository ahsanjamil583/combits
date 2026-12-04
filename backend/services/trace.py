def summarize_usage(calls: list[dict]) -> dict:
    totals = {}
    missing = {}
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        values = [call[key] for call in calls if call[key] is not None]
        totals[key] = sum(values) if values or not calls else None
        missing[key] = len(calls) - len(values)
    return {"calls": len(calls), "reported_tokens": totals, "calls_missing_usage": missing,
            "usage_complete": not any(missing.values())}
