"""Resolve corrections to an unconfirmed request before classifying a new intent."""
import re

from . import rojak


DAY = r"(?:esok|esk|tomorrow|tmrw?|today|hari ini|lusa|monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
TIME = r"(?:pagi|petang|morning|afternoon|evening|ptg|\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm))"
NEG = r"(?:bukan|bkn|not|tak nak|jangan|x nak|tak jadi)"
DROP = r"(?:tak jadi|tak boleh|x boleh|cannot|can't|cant)"
FIELD = {
    "service": r"(?:service|servis|treatment)",
    "location": r"(?:area|location|tempat|lokasi|kawasan)",
    "date": r"(?:date|day|tarikh|hari)",
    "time": r"(?:time|waktu|masa|jam)",
}


def wants_alternative(message, state, cfg):
    from .followups import clean
    text = clean(message).rstrip("?")
    if re.search(r"\b(?:confirm|sahkan|release|cancel|batalkan|jangan|don't|do not)\b", text):
        return False
    correction = edit(text, state, cfg)
    if correction and "answer" not in correction:
        return True
    if re.search(r"\b(?:tukar|change|switch|instead|alih|ganti|make it|i mean|move to|same time|masa sama|waktu sama)\b", text):
        return not re.search(r"\b(?:tak nak|no change|not changing|fee|charge|policy)\b", text)
    return bool(re.fullmatch(fr"(?:{DAY} )?{TIME}(?: boleh| can)?|{DAY}(?: boleh| can)?", text))


def edit(text, state, cfg):
    ctx = state.get("context") or {}
    if ctx.get("intent") not in {"book_appointment", "check_availability"}:
        return None
    text = text.rstrip("?!., ")
    timing = re.fullmatch(r"(.+?) (?:tu )?(?:habis|siap|finish(?:es)?|ends?)(?: at)? (?:pukul berapa|jam berapa|what time|when)", text)
    if timing and state.get("choices"):
        from .followups import selection
        index = selection(timing[1], len(state["choices"]))
        if index and 1 <= index <= len(state["choices"]):
            slot = state["choices"][index-1]
            return {"answer": f"Option {index} runs from {slot['start']} to {slot['end']}. Nothing is reserved yet."}
    if re.fullmatch(r"(?:yang |yg )?(?:tadi (?:tu )?)?(?:(?:service|servis|area|tarikh|lokasi) (?:apa|mana|bila)|"
                    r"(?:which|what) (?:area|service|date|location)(?: was it)?|what did i choose|recap|"
                    r"kat mana|bila)(?: tadi| again| ya| eh)*", text):
        parts = [ctx.get(k) for k in ("service", "location", "date", "preferredTime")]
        if not parts[-1] and ctx.get("preferredWindow") in {"morning", "afternoon", "evening"}:
            parts[-1] = ctx["preferredWindow"]
        if any(parts):
            return {"answer": "So far: " + " · ".join(filter(None, parts)) + ". Nothing is reserved yet."}

    names = cfg.nlu
    areas = rojak.location_alias_manifest(names.locations, names.locationAliases)
    aliases = {a["canonical"]: a["acceptedInputs"] for a in areas}
    groups = {"location": (names.locations, aliases), "service": (names.services, names.serviceAliases)}
    remaining = text
    withdrawn = set()
    for key, (options, synonyms) in groups.items():
        current = ctx.get(key)
        if current:
            variants = sorted({current, *synonyms.get(current, [])}, key=len, reverse=True)
            pattern = "(?:" + "|".join(re.escape(v.casefold()) for v in variants if v) + ")"
            remaining, count = reject(remaining, pattern)
            if count:
                withdrawn.add(key)
        _, conflict = rojak.configured_alias_match(remaining, options, synonyms)
        if conflict and re.search(r"\b(?:or|atau|ke|either|instead|tukar|change)\b", remaining):
            return {"missing": key}
    for key, pattern in (("date", DAY), ("time", TIME)):
        remaining, count = reject(remaining, pattern)
        if count:
            withdrawn.add(key)
    for key, name in FIELD.items():
        if re.search(fr"\b(?:(?:wrong|salah|silap|change|tukar|switch) (?:the )?{name}|{name} (?:salah|silap))\b", text):
            withdrawn.add(key)
    if not withdrawn and re.match(r"(?:change to|switch to|tukar ke|tukar kat) ", text):
        if (not rojak.match_location(text, names.locations, names.locationAliases)
                and not rojak.best_match(text, names.services, names.serviceAliases)
                and rojak.parse_temporal(text)["raw"] == "unspecified"
                and not re.search(fr"\b(?:{TIME}|earlier|later|awal|lewat|same time)\b|\d", text)):
            return {"missing": "target"}
    if not withdrawn:
        return None

    # Never infer a replacement from the rejected phrase or authorize a selection.
    remaining = re.sub(r"\b(?:tukar|change|switch)(?: ke| to)?\b", " ", remaining).strip(", ")
    remaining = re.sub(r"\s+", " ", remaining)
    temporal = rojak.parse_temporal(remaining)
    found = {
        "location": rojak.match_location(remaining, names.locations, names.locationAliases),
        "service": rojak.best_match(remaining, names.services, names.serviceAliases),
        "date": temporal["raw"] != "unspecified",
        "time": re.search(fr"\b{TIME}\b", remaining),
    }
    missing = [k for k in FIELD if k in withdrawn and not found[k]]
    if missing:
        updates = {k: found[k] for k in ("location", "service") if found[k]}
        if found["date"] and not temporal["ambiguityFlags"]:
            updates["date"] = temporal["anchorDate"]
        if found["time"] and not set(temporal["ambiguityFlags"]) - {"no explicit date"}:
            updates.update(preferredWindow=temporal["preferredWindow"], preferredTime=temporal["preferredTime"])
        return {"missing": missing[0], "clear": missing, "updates": updates}
    return {"replacement": remaining}


def reject(text, pattern):
    return re.subn(fr"\b(?:{NEG} (?:kat |at |at the )?{pattern}|{pattern} {DROP})\b", " ", text)


def clarify(edit, state, cfg):
    if "answer" in edit:
        return edit["answer"], state, None, "Request recap"
    ctx = dict(state["context"])
    ctx.update(edit.get("updates", {}))
    key = edit["missing"]
    for field in edit.get("clear", [key]):
        if field == "time":
            ctx.update(preferredWindow="anytime", preferredTime=None)
        elif field != "target":
            ctx[field] = ""
    prompt = {
        "service": "Which service instead? We offer " + ", ".join(cfg.nlu.services) + ".",
        "location": "Which area instead? We cover " + ", ".join(cfg.nlu.locations) + ".",
        "date": "Which other date would work?",
        "time": "What other time would suit you that day?",
        "target": "Which service or area should I change? We cover " + ", ".join(cfg.nlu.locations) + ".",
    }[key]
    return prompt, dict(state, context=ctx, choices=[], allowLater=False, awaitingRevision=key), None, "Clarify " + key
