"""``complete_json``: a reply cut off by the output limit is not asked again. On 2026-12-30 the first real 研究现状
spent 66,208 tokens that way: glm-5.4 used all 8,000 output tokens on its reasoning, and the retry did the same."""

from __future__ import annotations

import pytest

from app.base.llm.base import BaseLLM, LLMError, LLMResponse


class _Fixed(BaseLLM):
    is_demo = False

    def __init__(self, reply: LLMResponse):
        self.reply, self.calls = reply, 0

    def chat(self, messages, *, tools=None, json_mode=False, temperature=None, max_tokens=None):
        self.calls += 1
        return self.reply

    def describe(self):
        return {"provider": "test"}


def test_a_reply_cut_off_by_the_output_limit_fails_at_once():
    model = _Fixed(LLMResponse(content="", usage={}, finish_reason="length"))
    with pytest.raises(LLMError, match="截断"):
        model.complete_json("system", "prompt", max_tokens=32_000)
    assert model.calls == 1


def test_a_reply_that_is_not_json_still_gets_one_chance_to_be_fixed():
    model = _Fixed(LLMResponse(content="这不是 JSON。", usage={}, finish_reason="stop"))
    with pytest.raises(LLMError, match="可解析"):
        model.complete_json("system", "prompt")
    assert model.calls == 2
