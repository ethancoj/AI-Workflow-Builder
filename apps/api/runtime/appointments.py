"""Local test-chat calendar. A server-issued, rotating ticket binds each turn to a merchant and flow."""
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import date

from . import rojak as nlu
from . import dialogue
from . import cloud_nlu
from . import followups
from . import revisions
from . import conversation
from . import handoff
from . import date_order
from .catalogue import compile_names
from .engine import WorkflowError

DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()


def settings(data):
    try:
        split = lambda raw: [x.strip() for x in raw.split(",") if x.strip()]
        names = split(data["services"])
        minutes = [int(x) for x in split(data["minutes"])]
        areas = split(data["areas"])
        hours = split(data["hours"])
        closed = [date.fromisoformat(x).isoformat() for x in split(data.get("blackouts", ""))]
        if (not names or len(set(map(str.casefold, names))) != len(names) or not areas or len(names) != len(minutes)
                or not 0 <= int(data["buffer"]) <= 1440 or not 1 <= int(data["hold"]) <= 1440
                or any(x.lower() != "closed" and not re.fullmatch(r"[0-9]{2}:[0-9]{2}-[0-9]{2}:[0-9]{2}", x) for x in hours)
                or not all(1 <= m <= 1440 for m in minutes) or len(hours) != 7
                or any(x.lower() != "closed" and not nlu.parse_hours(x) for x in hours)):
            raise ValueError
        return nlu.RuntimeConfig(
            businessName=data["business"].strip() or "our team",
            businessType=data.get("industry") or "Appointment services",
            nlu=nlu.NluConfig(services=names, locations=areas, urgencyKeywords=split(data.get("urgent","")),
                serviceAliases=compile_names(names,data.get("serviceNames","")),
                locationAliases=compile_names(areas,data.get("areaNames",""),areas=True)),
            scheduling=nlu.SchedulingConfig(workingHours=dict(zip(DAYS,hours)),
                serviceDurations=dict(zip(names,minutes)), blackoutDates=closed,
                travelBufferMinutes=int(data["buffer"]), maxDailyBookings=int(data["cap"]),
                softLockMinutes=int(data["hold"])))
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise WorkflowError("Check service durations, areas, seven daily hours and booking limits.") from exc


def turn(merchant, flow, node, ticket, message, reply_plan=None, facts=None):
    cfg = settings(node.get("data"))
    revision = handoff.revision(flow, node["id"])
    path = handoff.path()
    seed = {}
    if facts and not ticket:
        facts = dict(facts)
        if "dateChoices" in facts:
            seed["dateChoices"] = facts.pop("dateChoices")
            seed["dateNeedsTime"] = facts.pop("dateNeedsTime", False)
        seed["context"] = nlu.ConversationContext(intent="check_availability", **facts).model_dump()
        if message.strip().casefold().rstrip("!.") in {"yes","ya","ok","can","boleh","sure","nak","yes please","check","book"}:
            message = "check availability"
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS chats(
            merchant TEXT, ticket TEXT PRIMARY KEY, revision TEXT, state TEXT,
            expires REAL, slot TEXT, confirmed INTEGER DEFAULT 0)""")
        # Read only a snapshot for inference. Revalidate the ticket after inference.
        snapshot = seed
        command = message.strip().casefold()
        if ticket:
            saved = db.execute("SELECT state,slot FROM chats WHERE merchant=? AND ticket=? AND revision=? AND confirmed=0 AND expires>?",
                               (merchant, ticket, revision, time.time())).fetchone()
            if not saved:
                raise WorkflowError("The conversation expired or changed. Reset test chat and start again.")
            snapshot = json.loads(saved[0])
            if saved[1]:
                command = "held"
        # Resolve option numbers before NLU can interpret them as a new time.
        options = snapshot.get("choices", [])
        number = followups.selection(message, len(options)) if options else None
        if number is not None and command != "held":
            message = command = f"book {number}"
        shortcut = re.fullmatch(r"(?:book|tempah)\s+(?:option\s*)?[0-9]{1,2}|held|confirm|release|sahkan|lepaskan", command)
        direct_area = bool((snapshot.get("context") or {}).get("service")) and nlu.is_location_only_followup(
            command, nlu.best_match(command, cfg.nlu.locations, cfg.nlu.locationAliases), cfg)
        if snapshot.get("dateChoices") or date_order.NUMERIC.search(command):
            decision, source = {"language": snapshot.get("language", "en")}, "date parser"
        elif seed and command == "check availability":
            decision, source = {}, "handoff"
        elif shortcut or (snapshot.get("awaitingRevision") and re.fullmatch(r"[1-3]", command)):
            decision, source = {}, "calendar"
        elif recall := conversation.recall(command):
            decision, source = {"recall": recall}, "search memory"
        elif questions := conversation.questions(message):
            decision, source = {"questions": questions}, "merchant facts"
        elif edit := revisions.edit(followups.clean(message), snapshot, cfg):
            decision, source = {"edit": edit, "language": snapshot.get("language", "en")}, "request context"
        elif direct_area:
            decision, source = {"language": snapshot.get("language", "en")}, "area parser"
        elif snapshot.get("context") and re.fullmatch(r"(?:esok|lusa|tomorrow|today|hari ini)(?: (?:pagi|petang|malam|morning|afternoon|evening))?[.?]?", command):
            decision, source = {"language":"ms" if command.startswith(("esok","lusa","hari")) else "en"}, "date parser"
        else:
            decision, source = dialogue.plan(message, cfg, snapshot)
        if snapshot.get("language") and (command in {"ok", "yes", "ya", "pj", "no", "yup"} or
                command in [x.casefold() for x in cfg.nlu.locations + cfg.nlu.services] or
                re.fullmatch(r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{4})?", command)):
            decision = dict(decision, language=snapshot["language"])
        db.execute("BEGIN IMMEDIATE")
        now = time.time()
        db.execute("DELETE FROM chats WHERE confirmed=0 AND expires<=?", (now,))
        state = seed
        if ticket:
            row = db.execute("SELECT state,slot,expires FROM chats WHERE merchant=? AND ticket=? AND revision=? AND confirmed=0",
                             (merchant,ticket,revision)).fetchone()
            if not row:
                raise WorkflowError("The conversation expired or changed. Reset test chat and start again.")
            state = json.loads(row[0])
            if row[1]:
                slot = json.loads(row[1])
                action = followups.held_action(message)
                questions = conversation.questions(message)
                if questions and not questions[1]:
                    viewed = state.get("alternative") or state
                    info = conversation.answer_questions(message, questions[0], viewed, cfg, held=True)
                    hint = "KEEP or choose another option." if state.get("alternative") else "Reply CONFIRM or RELEASE."
                    return (f"{info}\nYour original time {slot['date']} at {slot['start']} is still held. {hint}",
                            ticket, "Merchant questions during hold")
                if action != "release" and (state.get("alternative") or
                        (number is None and revisions.wants_alternative(message, state, cfg))):
                    return review_alternative(db, merchant, ticket, state, slot, cfg, message,
                                              max(1, int((row[2]-now+59)//60)))
                if action == "confirm":
                    from .booking_management import register, past
                    if past(slot):
                        db.execute("DELETE FROM chats WHERE ticket=?", (ticket,))
                        return "That time has passed. Please choose another time.", None, "Expired time"
                    ref = register(db, merchant, ticket, slot, cfg.scheduling)
                    db.execute("UPDATE chats SET confirmed=1,state='{}' WHERE ticket=?", (ticket,))
                    return (f"Test appointment confirmed for {slot['service']} in {slot['area']} on {slot['date']} at {slot['start']}.\n"
                            f"Your private booking code: {ref}\nKeep it private. Send the code to check, reschedule or cancel."), None, "Confirmed"
                if action != "release":
                    notice = ""
                    if number is not None and re.search(r"\b(?:tukar|change|instead|actually|switch)\b", message.casefold()):
                        # Keep the old hold until the alternative has passed the same calendar checks.
                        others = [json.loads(r[0]) for r in db.execute(
                            "SELECT slot FROM chats WHERE merchant=? AND ticket<>? AND slot IS NOT NULL", (merchant,ticket))]
                        _, _, replacement, _ = respond(cfg, f"book {number}", state, others, {})
                        if replacement:
                            slot = replacement
                            rotated = secrets.token_urlsafe(24)
                            db.execute("UPDATE chats SET slot=?,ticket=? WHERE ticket=?", (json.dumps(slot),rotated,ticket))
                            ticket = rotated
                            notice = "Changed. "
                        else:
                            notice = "That option isn't available. Your original hold remains. "
                    remaining = max(1, int((row[2]-now+59)//60))
                    return (f"{notice}{slot['service']} in {slot['area']} on {slot['date']} at {slot['start']} "
                            f"is held for about {remaining} more minutes. Reply CONFIRM or RELEASE."), ticket, "Awaiting confirmation"
                db.execute("DELETE FROM chats WHERE ticket=?", (ticket,))
                return "Time released. No booking was made.", None, "Released"
            db.execute("DELETE FROM chats WHERE ticket=?", (ticket,))
        occupied = [json.loads(r[0]) for r in db.execute(
            "SELECT slot FROM chats WHERE merchant=? AND slot IS NOT NULL", (merchant,))]
        answer, new_state, slot, note = respond(cfg, message, state, occupied, decision, reply_plan)
        if not slot:
            conversation.remember(state, new_state)
            new_state["recent"] = (state.get("recent", []) + [[message[:240], answer[:240]]])[-2:]
        new_state["language"] = decision.get("language") or state.get("language", "en")
        note += " | " + source + (" suggestion: " + decision["action"] if decision.get("action") else "")
        token = secrets.token_urlsafe(24)
        expiry = now + (cfg.scheduling.softLockMinutes * 60 if slot else 1800)
        db.execute("INSERT INTO chats VALUES(?,?,?,?,?,?,0)", (
            merchant,token,revision,json.dumps(new_state),expiry,json.dumps(slot) if slot else None))
        return answer, token, note


def review_alternative(db, merchant, ticket, state, slot, cfg, message, minutes):
    """One transaction, one hold. Exploring another time never extends its expiry."""
    current = f"{slot['service']} in {slot['area']} on {slot['date']} at {slot['start']}"
    prefix = f"{current} is held for about {minutes} more minutes."
    key = followups.clean(message)
    draft = state.get("alternative")
    if draft and key in {"keep", "keep original", "stick with original", "kekal", "asal", "yang asal"}:
        del state["alternative"]
        answer = prefix + " Reply CONFIRM or RELEASE."
        note = "Original hold retained"
    elif draft and followups.held_action(message) == "confirm":
        return (prefix + " No change confirmed. Choose a new option or reply KEEP before confirming the original.",
                ticket, "Clarify which hold")
    else:
        others = [json.loads(r[0]) for r in db.execute(
            "SELECT slot FROM chats WHERE merchant=? AND ticket<>? AND slot IS NOT NULL", (merchant, ticket))]
        if not draft:
            draft = {"context": dict(state["context"]), "choices": []}
        if draft.get("context") and re.search(r"\b(?:same time|masa sama|waktu sama)\b", key):
            # A selected 09:30 is more precise than the original 'morning' search.
            draft["context"].update(preferredTime=slot["start"], preferredWindow="anytime")
        options = draft.get("choices", [])
        index = followups.selection(message, len(options)) if options else None
        if index is not None:
            message = f"book {index}"
        edit = None if draft.get("dateChoices") else revisions.edit(key, draft, cfg)
        decision = {"edit": edit, "language": state.get("language", "en")}
        result, updated, replacement, detail = respond(cfg, message, draft, others, decision)
        if replacement:
            state, slot = updated, replacement
            answer = (f"Changed. {slot['service']} in {slot['area']} on {slot['date']} at {slot['start']} "
                      f"is held for about {minutes} more minutes. Reply CONFIRM or RELEASE.")
            note = "Replaced temporary hold"
        else:
            state["alternative"] = updated or {"context": draft.get("context"), "choices": []}
            if updated.get("choices") and (detail == "Conflict" or "slot_suggested" in detail
                                           or detail in {"Repeated options", "More options", "Option question"}
                                           or detail.startswith("Time preference")):
                ctx = updated["context"]
                lines = [f"Alternatives for {ctx['service']} in {ctx['location']} on {ctx['date']}:"]
                lines.extend(f"{i}. {s['start']}-{s['end']}" for i, s in enumerate(updated["choices"], 1))
                result = "\n".join(lines) + "\nReply with a number to switch."
            elif detail == "Conflict":
                result = "That alternative is no longer available. Try another time."
            elif detail == "Request recap":
                result = result.removesuffix(" Nothing is reserved yet.")
            elif detail == "Visit duration":
                result = result.split(". ")[0] + "."
            elif detail == "Price question":
                result = "The shop needs to confirm pricing. No change has been made."
            answer = f"{prefix}\n{result}\nKEEP retains the original. RELEASE gives it up."
            note = "Review alternative | " + detail
    fresh = secrets.token_urlsafe(24)
    db.execute("UPDATE chats SET state=?,slot=?,ticket=? WHERE ticket=?",
               (json.dumps(state), json.dumps(slot), fresh, ticket))
    return answer, fresh, note


def respond(cfg, message, state, occupied, decision, reply_plan=None):
    if decision.get("recall"):
        return conversation.history_reply(decision["recall"], state, cfg, occupied)
    if decision.get("questions"):
        topics, search = decision["questions"]
        if search:
            ms = bool(re.search(r"\b(?:nak|boleh|tempah|esok|pagi|petang)\b", search))
            answer, updated, slot, note = respond(cfg, search, state, occupied, {"language": "ms" if ms else "en"})
            if slot:
                return "Nothing is held. Please choose a time in a separate message.", state, None, "Clarify selection"
            facts = conversation.answer_questions(message, topics, updated, cfg, held=True)
            return facts + "\n" + answer, updated, slot, note + " with questions"
        updated = conversation.question_context(message, state, cfg)
        facts = conversation.answer_questions(message, topics, updated, cfg)
        return facts, dict(updated, answeredQuestions=True), None, "Merchant questions"
    pair = state.get("dateChoices")
    if pair:
        key = followups.clean(message)
        if key in {"reset", "start over", "mula semula", "cancel", "tak jadi", "stop"}:
            return "No time reserved. Let's start fresh.", {}, None, "Context reset"
        picked = date_order.selected(message, pair)
        if picked:
            message = picked
        elif nlu.parse_temporal(message)["raw"] == "unspecified":
            return date_order.prompt(pair, state.get("language") == "ms"), state, None, "Awaiting date order"
    if not state and message.strip().casefold().rstrip("!.") in {"yes", "ya", "boleh", "ok", "sure", "nak"}:
        message = "nak book"
    previous = nlu.ConversationContext(**state["context"]) if state.get("context") else None
    if state.get("awaitingRevision") and re.fullmatch(r"(?:book |option |slot )?[1-3]", followups.clean(message)):
        return revisions.clarify({"missing": state["awaitingRevision"]}, state, cfg)
    if edit := decision.get("edit"):
        if "replacement" not in edit:
            return revisions.clarify(edit, state, cfg)
        message = edit["replacement"]
    choice = re.fullmatch(r"(?:book|tempah)\s+(?:option\s*)?([0-9]{1,2})", message.strip().lower())
    if choice and not decision.get("edit"):
        choices = state.get("choices", [])
        index = int(choice[1])-1
        if not previous or not choices:
            return "Please ask for available times first.", state, None, "No matching option"
        if not 0 <= index < len(choices):
            numbers = ", ".join(str(i+1) for i in range(len(choices)))
            return f"That option isn't listed. Please choose from {numbers}. Nothing is reserved.", state, None, "Invalid option"
        selected = choices[index]
        exact = dict(anchorDate=selected["date"], preferredTime=selected["start"],
                     preferredWindow="anytime", ambiguityFlags=[])
        valid = nlu.generate_slots(previous.service, exact, cfg.scheduling, occupied)
        if selected not in valid:
            return followups.refresh_offer(state, previous, cfg, occupied, "Conflict")
        slot = dict(selected, service=previous.service, area=previous.location)
        answer = (f"{previous.service} in {previous.location} on {slot['date']} at {slot['start']} "
                  f"is held for {cfg.scheduling.softLockMinutes} minutes. Reply CONFIRM or RELEASE.")
        return answer, {"choices": choices, "context": state["context"]}, slot, "Temporary hold"
    if decision.get("action") in {"move_request", "cancel_request"}:
        answer = ("Nak tukar masa atau batal? Hantar RESCHEDULE atau CANCEL bersama kod BK- anda. Belum ada perubahan."
                  if decision["language"] == "ms" else
                  "Move or cancel an existing visit? Send RESCHEDULE or CANCEL with your BK- reference. Nothing has changed.")
        return answer, state, None, "Booking reference requested"
    follow = followups.followup(message, state, previous, cfg, occupied, decision)
    if follow:
        return follow
    message = followups.normalize_reply(message, previous)
    info = nlu.run_nlu(message, cfg, previous)
    temporal = nlu.parse_temporal(info["normalizedText"])
    if (date_order.NUMERIC.fullmatch(message.strip().rstrip("?.!"))
            and info["intent"] == "general_enquiry" and not previous):
        info.update(intent="check_availability", missingFields=["service", "location"])
    if pair and picked and state.get("dateNeedsTime"):
        temporal["ambiguityFlags"].append("ambiguous time")
    if previous and re.search(r"\b(same time|masa sama|waktu sama)\b", message) and not temporal["preferredTime"] and temporal["preferredWindow"] == "anytime":
        temporal.update(preferredTime=previous.preferredTime, preferredWindow=previous.preferredWindow)
    if previous and temporal["raw"] == "unspecified" and "ambiguous time" in temporal["ambiguityFlags"]:
        temporal = nlu.parse_temporal(info["normalizedText"], previous.preferredWindow)
    # Resolve a new question before a pending booking can inherit the old intent.
    if cloud_nlu.enabled() and decision.get("action") in {"price", "hours", "duration", "coverage", "services", "human"}:
        dialogue.refine(info, previous, cfg, decision)
    nlu.apply_conversation_context(info, temporal, previous, cfg)
    area_answer = previous and previous.service and nlu.is_location_only_followup(
        info["normalizedText"], info["location"], cfg)
    if not area_answer:
        dialogue.refine(info, previous, cfg, decision)
    info["bookingAuthorized"] = False
    active = info["intent"] in nlu.SCHEDULING_INTENTS
    flags = temporal["ambiguityFlags"]
    missing = info["missingFields"]
    if active and flags:
        missing.append("time" if all("time" in f for f in flags) else "date")
    slots = nlu.generate_slots(info["service"], temporal, cfg.scheduling, occupied) if active and not missing else []
    status = ("not_applicable" if not active else "awaiting_customer_details" if missing else
              "slot_suggested" if slots else "no_available_slot")
    schedule = dict(status=status, temporal=temporal, suggestedSlots=slots, missingDetails=missing, softLock=None)
    ctx = nlu.next_context(info, temporal, previous, active)
    if active and temporal.get("dateChoices"):
        ms = decision.get("language") == "ms" or bool(re.search(r"\b(nak|kul|ptg|pukul|petang|pagi|dekat)\b", message.lower()))
        decision["language"] = "ms" if ms else "en"
        pair = temporal["dateChoices"]
        pending = {"context": ctx, "choices": [], "dateChoices": pair,
                   "dateNeedsTime": any("time" in f for f in flags)}
        return date_order.prompt(pair, ms), pending, None, "Awaiting date order"
    if active and missing == ["date"] and temporal["preferredTime"] and flags == ["no explicit date"]:
        # Acknowledge the exact preference without passing it through a language model.
        service, area, clock = info["service"], info["location"], temporal["preferredTime"]
        ms = decision.get("language") == "ms" or re.search(r"\b(nak|kul|ptg|pukul|petang|pagi)\b", message.lower())
        question = (f"Untuk {service} di {area} pukul {clock}, hari apa yang sesuai?" if ms else
                    f"Which day should I check for {service} in {area} at {clock}?")
        if ms:
            decision["language"] = "ms"
        note = " · ".join([info["intent"], service, area, info["urgency"], status])
        return question, {"context": ctx, "choices": []}, None, note
    selectable = slots if info["intent"] in {"book_appointment","check_availability"} else []
    if selectable:
        answer = followups.menu(nlu.ConversationContext(**ctx), slots, decision.get("language") == "ms")
    else:
        answer = (dialogue.chat_reply(cfg,info,decision,missing,status,previous)
                  or nlu.build_reply(cfg,info,schedule,previous))
        # Questions between turns must not consume the previously offered times.
        if previous and (info["intent"] == "request_quote" or
                         info.get("enquiryTopic") in {"hours","duration","services","thanks","coverage","greeting","facilities","offering","human"}):
            ctx = state.get("context")
            selectable = state.get("choices", [])
            if selectable and info["intent"] == "request_quote":
                answer = ("Harga perlu disahkan oleh kedai. Slot tadi belum ditempah. Balas BOOK dan nombor pilihan."
                          if decision.get("language") == "ms" else
                          "The shop needs to confirm pricing. Your options are still listed. Reply BOOK and the option number to check again.")
        elif previous and not ctx and info["intent"] == "general_enquiry" and not info.get("enquiryTopic"):
            ctx = state.get("context")
            if state.get("choices") and not re.search(r"\b(?:no|tak|jangan|not|wrong|bukan|cancel|instead)\b",message.lower()):
                answer = "I didn't catch that. Reply 'slot tadi' to see the options again or give me another date."
                selectable = state["choices"]
    if reply_plan is not None and not selectable and not cloud_nlu.enabled():
        from .reply_bridge import make_plan
        reply_plan.update(make_plan(cfg, info, decision, status, missing, previous, temporal))
    note = " · ".join(filter(None,[info["intent"],info["service"],info["location"],info["urgency"],status]))
    updated = {"context":ctx, "choices":selectable,
               "allowLater": bool(slots) or state.get("allowLater", False)}
    if state.get("awaitingRevision") and ctx == state.get("context") and not selectable:
        updated["awaitingRevision"] = state["awaitingRevision"]
    return answer, updated, None, note
