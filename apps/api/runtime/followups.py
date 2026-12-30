"""Context-bound replies. Only full, affirmative selections authorize a hold."""
import re


def clean(text):
    text = re.sub(r"\s+", " ", text.casefold().replace("’", "'")).strip()
    text = re.sub(r"^(?:(?:ok(?:ay)?|eh|actually|sorry|boss|so|then|alright)[, ]+)+", "", text)
    return re.sub(r"(?:[, ]+(?:please|pls|plz|ya|lah|la|ah|eh|boss|tu|je|jer|tau|thanks|tq|pulak|dulu|then))*[.!]*$", "", text)


def selection(text, count):
    # Do not extract a digit from a question, time, date, negation or quantity.
    match = re.fullmatch(
        r"(?:(?:i(?:'ll| will) take|i want|saya nak|nak|pilih|ambil|can take|take|book|tempah|tukar ke|change to|switch to) )?"
        r"(?:(?:the|yang|yg|slot|option|number|nombor|no\.?|ke)[ ]*)*"
        r"([0-9]{1,2}|first|second|third|1st|2nd|3rd|pertama|kedua|ketiga|last|terakhir|middle)"
        r"(?: one| slot)?(?: can| instead)?", clean(text))
    if not match:
        return None
    word = match[1]
    if word.isdigit():
        return int(word)
    if word == "middle":
        return 2 if count == 3 else None
    if word in ("last", "terakhir"):
        return count
    return 1 + "first second third 1st 2nd 3rd pertama kedua ketiga".split().index(word) % 3


def held_action(text):
    key = clean(text)
    if key in {"confirm", "sahkan", "yes confirm", "confirm it", "confirm booking", "confirmkan"}:
        return "confirm"
    if key in {"release", "lepaskan", "cancel", "tak jadi", "x jadi", "batalkan", "cancel slot", "cancel je"}:
        return "release"
    return "review"


def menu(previous, slots, ms=False):
    lines = [f"{previous.service} in {previous.location} on {slots[0]['date']}:"]
    lines.extend(f"{i}. {s['start']}-{s['end']}" for i, s in enumerate(slots, 1))
    lines.append("Belum ditempah. Balas dengan nombor pilihan, contohnya 1 atau BOOK 1."
                 if ms else "Nothing is reserved yet. Reply with the option number to hold a time, e.g. 1 or BOOK 1.")
    return "\n".join(lines)


def refresh_offer(state, previous, cfg, occupied, note, *, repeat=False):
    """Recheck inside the caller's calendar transaction. Never reserve a replacement."""
    from . import rojak
    old = state["choices"]
    ms = state.get("language") == "ms"
    query = dict(anchorDate=old[0]["date"], preferredWindow=previous.preferredWindow,
                 preferredTime=previous.preferredTime, ambiguityFlags=[])
    available = rojak.generate_slots(previous.service, query, cfg.scheduling, occupied, limit=None)
    if repeat and all(slot in available for slot in old):
        return menu(previous, old, ms), state, None, note
    # Keep the displayed range for narrowed lists. Do not silently relax an exact time.
    fresh = [slot for slot in old if slot in available]
    if not fresh and not previous.preferredTime and state.get("allowLater"):
        fresh = [slot for slot in available if slot["start"] > old[-1]["start"]][:3]
    if fresh:
        lead = ("Slot tadi dah tak tersedia. Ini pilihan terkini:" if ms else
                "Availability has changed. Please choose from the updated times:")
        answer = lead + "\n" + menu(previous, fresh, ms)
    else:
        answer = ("Slot tadi dah tak tersedia. Belum ada tempahan. Nak cuba waktu atau tarikh lain?" if ms else
                  "That time is no longer available. Nothing is reserved. What other time or day would suit you?")
    return answer, dict(state, choices=fresh), None, note


def followup(message, state, previous, cfg, occupied, decision):
    """Handle short interruptions without losing the displayed numbering."""
    from . import rojak
    text = clean(message.strip().rstrip("?"))
    choices = state.get("choices", [])
    if re.fullmatch(r"(?:forget it(?: lah)? )?(?:start over|start again|reset|mula semula)", text):
        return "Let's start fresh. Which service do you need?", {}, None, "Context reset"
    if not previous or not choices:
        return None
    if text in {"thanks", "thank you", "tq", "terima kasih", "thx"}:
        return "You're welcome! You can still choose from the listed times.", state, None, "Acknowledged"
    if re.search(r"\b(?:jangan (?:book|tempah)|tak (?:nak|jadi) book|don'?t book|do not book|hold off|cancel|tak jadi|not booking)\b", text):
        return ("Nothing is booked. I've cleared those options. Ask for times again when ready.",
                dict(state, choices=[]), None, "Options withdrawn")
    if re.fullmatch(r"(?:wait|kejap|jap|tunggu|gimme a sec|hold on|brb|let me check)(?: (?:a|ah|i|nak|check|tanya|first|dulu|sikit|sat|sekejap|wife|with|my|husband|boss))*", text):
        return "Sure, take your time. Nothing is reserved yet.", state, None, "Paused"
    if re.fullmatch(r"(?:ada |got )?[2-9]\s*(?:units?|biji)", text):
        return ("Those times are for one service. Please check with the shop for multiple units. "
                "Nothing is reserved.", dict(state, choices=[]), None, "Multiple units need review")
    period = r"(?:pagi|morning|petang|afternoon|esok|tmrw?|tomorrow|lusa|today|hari ini)"
    negative = r"(?:cannot|can't|cant|tak boleh|x boleh|tak nak|not|no)"
    if re.fullmatch(fr"(?:{period} {negative}|{negative} {period})", text):
        reset_date = bool(re.search(r"\b(esok|tmrw?|tomorrow|lusa|today|hari ini)\b", text))
        ctx = dict(state["context"])
        if reset_date:
            ctx["date"] = ""
        else:
            ctx.update(preferredWindow="anytime", preferredTime=None)
        question = "Which other date would work?" if reset_date else "What other time would suit you that day?"
        return question, dict(state, context=ctx, choices=[]), None, "Preference withdrawn"
    if re.search(r"\b(?:bukan|not|wrong area|wrong location)\b", text) and previous.location:
        areas = rojak.location_alias_manifest(cfg.nlu.locations, cfg.nlu.locationAliases)
        matched = [a["canonical"] for a in areas if any(rojak.contains_phrase(text, alias)
                   for alias in a["acceptedInputs"])]
        if matched == [previous.location] or "wrong area" in text or "wrong location" in text:
            ctx = dict(state["context"], location="")
            return ("Which area instead? We cover " + ", ".join(cfg.nlu.locations) + ".",
                    dict(state, context=ctx, choices=[]), None, "Area withdrawn")
    if re.fullmatch(r"(?:berapa|brp|harga|how much|price|mahal tak)(?: ni| tu| ya| eh)?", text):
        return "Harga perlu disahkan oleh kedai. Slot tadi masih belum ditempah.", state, None, "Price question"
    if re.search(r"\b(?:repeat|ulang|show again|list again|slot tadi|slots again|pilihan tadi)\b", text):
        return refresh_offer(state, previous, cfg, occupied, "Repeated options", repeat=True)
    if re.search(r"\b(?:pukul berapa|jam berapa|what time|which time|what was|start when)\b", text) and not re.search(r"\b(latest|earliest)\b", text):
        return refresh_offer(state, previous, cfg, occupied, "Option question", repeat=True)
    query = re.fullmatch(r"(.+?) (?:still available|available|boleh(?: tak)?|can or not|masih ada(?: tak)?|ok tak|can ah)", text)
    if query:
        index = selection(query[1], len(choices))
        if index and 1 <= index <= len(choices):
            slot = choices[index-1]
            exact = dict(anchorDate=slot["date"], preferredWindow="anytime", preferredTime=slot["start"], ambiguityFlags=[])
            if slot in rojak.generate_slots(previous.service, exact, cfg.scheduling, occupied):
                return (f"Option {index} ({slot['start']}-{slot['end']}) is available now. "
                        f"Reply BOOK {index} to hold it.", state, None, "Checked option")
            return refresh_offer(state, previous, cfg, occupied, "Option unavailable")
    text = re.sub(r"^ada (?:yg|yang) ", "ada ", text)
    bound = re.fullmatch(r"(?:anything |got )?(after|before|lepas|sebelum) (\d{1,2}(?::\d{2})?\s*(?:am|pm))(?: got| boleh| can)?", text)
    if bound or re.fullmatch(r"(?:ada |got |any |anything |boleh |can )*(?:lagi |lebih |a bit )*(?:lewat|lambat|later|earlier|awal)(?: sikit| a bit| tak| lagi| one| slot| boleh| can)*", text):
        later = not re.search(r"\b(?:earlier|awal|before|sebelum)\b", text)
        pivot = choices[-1 if later else 0]["start"]
        if bound:
            pivot = rojak.parse_temporal(bound[2]).get("preferredTime")
            if not pivot:
                return "What time do you mean?", state, None, "Invalid boundary"
        temporal = dict(anchorDate=choices[0]["date"], preferredWindow="anytime",
                        preferredTime=None, ambiguityFlags=[])
        available = rojak.generate_slots(previous.service, temporal, cfg.scheduling, occupied, limit=None)
        options = ([s for s in available if s["start"] > pivot][:3] if later else
                   [s for s in available if s["start"] < pivot][-3:])
        if not options:
            return "No other times in that direction that day. Want to try another date?", state, None, "No more options"
        context = dict(state["context"], preferredTime=None, preferredWindow="anytime")
        return menu(previous, options), dict(state, context=context, choices=options, allowLater=False), None, "More options"
    return interpret_offer(text, state, previous, cfg, occupied, decision)


def interpret_offer(text, state, previous, cfg, occupied, decision):
    """Accept read-only semantic hints only when the request still fits this offer."""
    from . import rojak, dialogue
    ms = decision.get("language") == "ms"
    choices = state["choices"]
    action = decision.get("action")
    parsed = rojak.parse_temporal(text)
    # Explicit revisions always go through the main entity and time parser.
    info = rojak.run_nlu(text, cfg, previous)
    if (parsed["raw"] != "unspecified" or parsed["preferredTime"] or
            parsed["preferredWindow"] != "anytime" or "ambiguous time" in parsed["ambiguityFlags"]
            or info["location"] or info["service"] or info["intent"] in
            {"reschedule_appointment", "cancel_appointment", "service_complaint"}
            or info["enquiryTopic"] in {"coverage", "hours", "services", "human"}):
        return None
    if info["enquiryTopic"] == "duration":
        action = "duration"
    elif re.search(r"\b(?:before lunch|sebelum lunch|sebelum makan tengah hari)\b", text):
        action = "morning"
    elif re.search(r"\b(?:too early|awal sangat|terlalu awal|push (?:it |that |the visit )?back|lambat skit)\b", text):
        action = "later"
    elif re.search(r"\b(?:too late|lambat sangat|terlalu lewat)\b", text):
        action = "earlier"
    elif re.search(r"\b(?:latest|paling lewat|last available)\b", text):
        action = "latest"
    elif re.search(r"\b(?:earliest|paling awal|first available)\b", text):
        action = "earliest"
    elif re.search(r"\b(?:how long|how much (?:of my day|time)|set aside|berapa lama|ambil masa)\b", text):
        action = "duration"
    elif re.search(r"\b(?:am i booked|booked already|dah book ke|confirmed yet|is it booked)\b", text):
        action = "booking_status"
    elif re.search(r"\b(?:remind me|one more time|what did i (?:pick|choose)|timings again)\b", text):
        action = "repeat_options"
    elif re.search(r"\b(?:get back to you|ask my|check with|tanya dulu|think about it|sleep on it|mull it over|fikir dulu)\b", text):
        action = "pause"
    elif re.search(r"\b(?:discount|diskaun|cheaper|cash|murah)\b", text):
        return ("Saya tak ada maklumat diskaun. Boleh semak dengan kedai dulu. Slot tadi belum ditempah."
                if ms else "I can’t verify discounts here. Please check with the shop. Your times are still listed.",
                state, None, "Payment question")
    elif action == "availability" and info["intent"] == "general_enquiry" and not info["enquiryTopic"]:
        return (f"Masih untuk {previous.date} di {previous.location}? Nak lebih awal atau lewat?" if ms else
                f"Still looking at {previous.date} in {previous.location}? Would earlier or later work better?",
                state, None, "Clarify time preference")
    elif action not in dialogue.OFFER_ACTIONS and action != "duration":
        return None
    if action == "pause":
        return ("Boleh, ambil masa dulu. Bila dah sedia, pilih nombor slot tadi." if ms else
                "Of course. Just send the option number when you’re ready. I’ll check it again then.",
                state, None, "Paused")
    if action in ("repeat_options", "booking_status"):
        intro = ("Ini pilihan tadi." if ms else "Here are the times we discussed.")
        if action == "booking_status":
            intro = "Belum, ini baru cadangan masa." if ms else "Not yet. These are just suggestions."
        return intro + "\n" + menu(previous, choices, ms), state, None, "Offer recap"
    if action == "duration":
        minutes = cfg.scheduling.serviceDurations[previous.service]
        answer = (f"Untuk {previous.service}, lebih kurang {minutes} minit. Nak pilih slot yang mana?" if ms
                  else f"Allow about {minutes} minutes for {previous.service}. Which time suits you?")
        return answer, state, None, "Visit duration"
    if action not in {"earliest", "latest", "morning", "earlier", "later"}:
        return None
    window = "morning" if action == "morning" else "anytime"
    query = dict(anchorDate=choices[0]["date"], preferredWindow=window, preferredTime=None, ambiguityFlags=[])
    available = rojak.generate_slots(previous.service, query, cfg.scheduling, occupied, limit=None)
    if action == "latest":
        options = available[-1:]
    elif action == "earliest":
        options = available[:1]
    elif action == "later":
        options = [s for s in available if s["start"] > choices[-1]["start"]][:3]
    elif action == "earlier":
        options = [s for s in available if s["start"] < choices[0]["start"]][-3:]
    else:
        options = available[:3]
    if not options:
        return ("Tak ada slot lain yang sesuai hari itu. Nak cuba hari lain?" if ms else
                "I couldn’t find a matching time that day. Would another day work?", state, None, "No match")
    context = dict(state["context"], preferredWindow=window, preferredTime=None)
    return menu(previous, options, ms), dict(state, context=context, choices=options, allowLater=False), None, "Time preference " + action


def normalize_reply(message, previous):
    text = message.lower().strip()
    text = re.sub(r"\b(\d{1,2})\.(\d{2})\s*(am|pm)\b", r"\1:\2\3", text)
    if re.search(r"\b(?:aircond?|ac|unit|breaker|compressor)\b", text):
        text = re.sub(r"\b(?:asyik |selalu |keeps? )trip(?:ping)?\b", "stop working", text)
    if previous:
        text = re.sub(r"\b(?:esok|tomorrow|today|hari ini|lusa|pagi|morning|petang|afternoon)"
                      r"\s+(?:tak boleh|cannot|can't|x boleh|tak jadi)(?: la| lah)?[, ]+"
                      r"(?=(?:lusa|esok|tomorrow|today|petang|afternoon|morning|pagi)\b)", "", text)
        text = re.sub(r"\s+(?:je|jer|lah|la|boleh tak|can ah)[?.!]*$", "", text)
    return text
