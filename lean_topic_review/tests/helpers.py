import json
import re


class FakeClient:
    """Returns queued responses per topic; records every request."""

    def __init__(self, responses):
        self.responses = {k: list(v) for k, v in responses.items()}
        self.calls = []

    def complete(self, model, messages, options, ccfg):
        topic = int(re.search(r"TOPIC ID: (\d+)", messages[1]["content"]).group(1))
        self.calls.append((topic, messages))
        item = self.responses[topic].pop(0)
        if isinstance(item, Exception):
            raise item
        return item, {"usage": None, "response_model": model, "finish_reason": "stop"}


def good(card, **over):
    obj = {
        "topic_id": card["topic_id"],
        "short_content_label": "Pouring Tea Into Cups",
        "primary_content_category": "everyday_activities_spaces",
        "classification_status": "clear",
        "brief_evidence_summary": "Sentences across many books describe pouring tea.",
        "supporting_sentence_ids": [s["sentence_id"] for s in card["random_sentences"]][:2],
    }
    obj.update(over)
    return json.dumps(obj)


MODEL_INFO = {"supported_parameters": ["structured_outputs", "temperature", "max_tokens"]}
