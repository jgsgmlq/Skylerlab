"""The one provider-specific switch the callers ask for by name: whether the model thinks before it answers."""

from __future__ import annotations

from app.base.llm import thinking_option


def test_glm_is_asked_to_think_or_not_and_other_providers_are_asked_nothing():
    assert thinking_option("glm", True) == {"thinking": {"type": "enabled"}}
    assert thinking_option("glm-flash", False) == {"thinking": {"type": "disabled"}}
    assert thinking_option("openai", True) == {}  # what a provider might refuse is not sent
    assert thinking_option("demo", False) == {} and thinking_option("", True) == {}
