from typing import Dict, List

import tiktoken

# A single universal encoding used as a resource-metering proxy across every
# provider (Groq, Azure OpenAI) and both streaming/non-streaming calls. This is
# an ESTIMATE, not the provider's actual billed token count -- accurate enough
# for fair-usage metering and abuse prevention, not for financial reconciliation.
# Swap in provider-reported `usage` fields later if exact-cost billing matters.
_ENCODING = tiktoken.get_encoding("cl100k_base")

# Per-message overhead budget (role/name framing tokens), matching the common
# heuristic used when an exact per-model chat template isn't available.
_PER_MESSAGE_OVERHEAD = 4


def count_text_tokens(text: str) -> int:
    if not text:
        return 0
    return len(_ENCODING.encode(text))


def count_message_tokens(messages: List[Dict[str, str]]) -> int:
    return sum(count_text_tokens(m.get("content", "")) + _PER_MESSAGE_OVERHEAD for m in messages)
