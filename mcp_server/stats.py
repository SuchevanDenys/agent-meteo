"""Statistici calculate în cod (nu de model)."""


def summarize_series(values):
    """count, min, max, mean, total pentru valorile numerice; None/NaN/text sunt ignorate și numărate în `ignored`."""
    values = list(values or [])
    clean = [
        float(v)
        for v in values
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v
    ]
    if not clean:
        return {"ok": False, "error_type": "invalid_input", "error": "Seria nu conține nicio valoare numerică."}
    return {
        "ok": True,
        "count": len(clean),
        "ignored": len(values) - len(clean),
        "min": round(min(clean), 2),
        "max": round(max(clean), 2),
        "mean": round(sum(clean) / len(clean), 2),
        "total": round(sum(clean), 2),
    }
