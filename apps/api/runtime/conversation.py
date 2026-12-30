"""Bounded in-session search history and read-only merchant questions."""
from datetime import date
import re

from . import followups, rojak


def remember(old, new):
    """Store search criteria, never stale slot numbers, permissions or transcripts."""
    if not new.get("context"):
        return
    history = list(new.get("searches", old.get("searches", [])))
    if new.get("choices"):
        ctx = new["context"]
        facts = {k: ctx.get(k) for k in ("service", "location", "date", "preferredWindow", "preferredTime")}
        if not history or history[-1] != facts:
            history.append(facts)
        if len(history) > 5:
            history = history[:1] + history[-4:]
    if history:
        new["searches"] = history


def recall(text):
    key = followups.clean(text.rstrip("?! "))
    patterns = (
        ("original", r"what was (?:my |the )?(?:original|first) (?:plan|request|choice)|mula mula (?:apa|macam mana)"),
        ("previous", r"what was (?:my |the )?previous (?:plan|request|choice)|tadi sebelum tukar macam mana"),
        ("restore", r"(?:go back|switch back|back) to (?:my |the )?(?:original|first)(?: plan| request| one)?|balik (?:ke )?(?:yang asal|macam mula mula)"),
        ("undo", r"undo(?: (?:my |the )?last change)?|go back one step|undur satu langkah"),
    )
    return next((action for action, pattern in patterns if re.fullmatch(pattern, key)), None)


def history_reply(action, state, cfg, occupied):
    history = state.get("searches", [])
    index = 0 if action in {"original", "restore"} else -2
    if not history or (index == -2 and len(history) < 2):
        return "I don't have an earlier search in this chat yet.", state, None, "No earlier search"
    facts = history[index]
    when = facts["preferredTime"] or facts["preferredWindow"]
    summary = f"{facts['service']} in {facts['location']} on {facts['date']} ({when})"
    if action in {"original", "previous"}:
        return f"You asked about {summary}. Your current options haven't changed.", state, None, "Search recap"
    ctx = rojak.ConversationContext(**facts, intent="check_availability")
    criteria = dict(anchorDate=ctx.date, preferredTime=ctx.preferredTime,
                    preferredWindow=ctx.preferredWindow, ambiguityFlags=[])
    slots = rojak.generate_slots(ctx.service, criteria, cfg.scheduling, occupied)
    answer = (followups.menu(ctx, slots, state.get("language") == "ms") if slots else
              f"No times left for {summary}. What other day works for you?")
    kept = history[:-1] if action == "undo" else history
    return answer, {"context": ctx.model_dump(), "choices": slots, "searches": kept}, None, "Rechecked earlier search"


TOPICS = {
    "duration": r"how long|how much time|duration|(?:berapa|brp) (?:lama|minit|jam)|ambil masa",
    "price": r"how much(?! time)|price|cost|harga|mahal|charges?|berapa rm|brp rm",
    "hours": r"opening hours|working hours|open|close[ds]?|buka|tutup",
    "coverage": r"cover(?:age)?|which areas?|area mana|kawasan mana|lokasi mana",
    "services": r"what services?|services? apa|servis apa|buat apa|apa servis|what do you offer",
    "end": r"habis pukul berapa|siap pukul berapa|ends? what time|what time (?:does it )?end",
}


def questions(message):
    text = rojak.normalize(message)
    if re.search(r"\b(?:cancel|release|refund|confirm|reschedule|batal|tak jadi|bukan|tukar|instead|change (?:my|to|the)|don't|jangan|not)\b", text):
        return None
    topics = [key for key, pattern in TOPICS.items() if re.search(fr"\b(?:{pattern})\b", text)]
    # Only an explicit standalone search clause may start a new search.
    parts = re.split(r"[,;?!&]+|\s+(?:and|dan|also|pastu|then|plus)\s+|"
                     r"\s+(?=how (?:long|much)\b|(?:brp|berapa) (?:lama|harga)\b|harga (?:brp|berapa|macam)\b)", text)
    search = next((p.strip() for p in parts if re.match(
        r"^\s*(?:(?:hi|boss|can|boleh|nak|i|want|to|please|pls|tolong) )*(?:book|tempah|check slot|check availability)\b", p)), None)
    if search and (len(parts) < 2 or re.fullmatch(r"(?:book|tempah)\s+(?:option\s*)?\d+", search)
                   or any(re.search(fr"\b(?:{v})\b", search) for v in TOPICS.values())):
        search = None
    if len(topics) < 2 and not (search and topics):
        return None
    return topics, search


def question_context(message, state, cfg):
    if state.get("context"):
        return state
    info = rojak.run_nlu(message, cfg)
    if not info["service"]:
        return state
    ctx = rojak.ConversationContext(intent="general_enquiry", enquiryTopic="selected_service",
                                    service=info["service"], location=info["location"])
    return dict(state, context=ctx.model_dump())


def answer_questions(message, topics, state, cfg, held=False):
    text = rojak.normalize(message)
    ms = bool(re.search(r"\b(?:berapa|brp|harga|korang|buka|tutup|mahal|mana|ambil|servis|habis)\b", text))
    ctx = state.get("context") or {}
    names = cfg.nlu
    service, conflict = rojak.configured_alias_match(text, names.services, names.serviceAliases)
    service = service or ctx.get("service")
    answers = []
    if "duration" in topics:
        mins = cfg.scheduling.serviceDurations.get(service)
        if mins and not conflict:
            answers.append(f"{service} biasanya ambil {mins} minit." if ms else f"Allow about {mins} minutes for {service}.")
        else:
            answers.append("Servis yang mana ya?" if ms else "Which service would you like a duration for?")
    if "end" in topics:
        options = state.get("choices", [])
        match = re.search(r"\b(?:(?:yang|yg|option|slot) ([1-3])|"
                          r"(first|second|third|pertama|kedua|ketiga))\b", text)
        n = followups.selection(match[1] or match[2], len(options)) if match else None
        if n and n <= len(options):
            end = options[n-1]["end"]
            answers.append(f"Pilihan {n} habis pukul {end}." if ms else f"Option {n} ends at {end}.")
        else:
            answers.append("Pilihan nombor berapa?" if ms else "Which option do you mean?")
    if "services" in topics:
        answers.append(("Kami tawarkan " if ms else "We offer ") + ", ".join(names.services) + ".")
    if "coverage" in topics:
        answers.append(("Kami cover " if ms else "We cover ") + ", ".join(names.locations) + ".")
    if "hours" in topics:
        parsed = rojak.parse_temporal(text)
        day = ctx.get("date") if parsed["raw"] == "unspecified" else parsed["anchorDate"]
        hours = cfg.scheduling.workingHours
        if day and not any("date" in flag and flag != "no explicit date" for flag in parsed["ambiguityFlags"]):
            span = hours.get(date.fromisoformat(day).strftime("%A").lower())
            if day in cfg.scheduling.blackoutDates:
                span = "closed"
            if span and span.lower() == "closed":
                answers.append(f"Kami tutup pada {day}." if ms else f"We're closed on {day}.")
            elif span:
                answers.append(f"Pada {day}, kami buka {span}." if ms else f"We're open {span} on {day}.")
            else:
                answers.append("Please check opening hours with the shop.")
        elif not day and len(set(hours.values())) == 1:
            answers.append(("Waktu biasa " if ms else "Usual hours are ") + next(iter(hours.values())) + ".")
        else:
            answers.append("Nak semak hari apa?" if ms else "Which day should I check?")
    if "price" in topics:
        answers.append("Harga kena semak dengan kedai dulu ya." if ms else "The shop will need to confirm the price.")
    if state.get("choices") and not held and not state.get("answeredQuestions"):
        answers.append("Masih boleh pilih nombor tadi." if ms else "You can still choose from the times above.")
    return " ".join(answers)
