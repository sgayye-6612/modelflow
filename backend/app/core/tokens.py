"""
Rough token estimate BEFORE we call a provider (the real count only comes back afterwards).
~4 characters per token is the usual rule of thumb for English text. It is deliberately
used only for limits and reservations - billing always uses the provider's real numbers.
"""


def estimate_input_tokens(messages: list[dict]) -> int:
    chars = sum(len(m.get("content", "")) for m in messages)
    return chars // 4 + 4 * len(messages) + 3  # + small per-message overhead
