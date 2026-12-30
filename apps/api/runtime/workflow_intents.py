"""Local bridge for the teammate's Services.classify_intent protocol at 38136dc.

This adapter only selects condition exits. The scheduler must separately
check service, location, time, consent and availability before any hold.
"""
import re
from .rojak import RuntimeConfig, run_nlu


class WorkflowIntentAdapter:
    def __init__(self, config: RuntimeConfig):
        # Use the deterministic route. Keep network requests out of the async graph.
        self.config = config.model_copy(deep=True)
        self.config.nlu.engine = "rules"

    async def classify_intent(self, text: str, intents: list[str]) -> str | None:
        offered = {name.strip().casefold(): name for name in intents if name.strip()}
        if not text.strip() or not offered:
            return None
        result = run_nlu(text, self.config)
        intent = result["intent"]
        if intent == "request_quote":
            explicit = re.search(r"\b(?:quote|quotation|estimate|sebut harga)\b", result["normalizedText"])
            # A price question alone should not trigger a request for a photo.
            choices = ["quote_request" if explicit else "pricing_inquiry", intent]
        elif intent == "general_enquiry":
            choices = ["greeting", intent] if result["enquiryTopic"] == "greeting" else [intent]
        else:
            choices = {
                "book_appointment": ["booking", intent],
                "service_complaint": ["complaint", intent],
                "reschedule_appointment": ["reschedule", intent],
            }.get(intent, [intent])
        return next((offered[key] for key in choices if key in offered), None)
