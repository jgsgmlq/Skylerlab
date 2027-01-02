"""The rule for every prompt. The prompts themselves live with their domain, each in its ``prompts.py``:
``app/collect/prompts.py``, ``app/knowledge/prompts.py``, ``app/research/prompts.py``, ``app/studio/prompts.py`` and
``app/me/prompts.py``.

Each prompt states a goal, the principles that must not be traded away (evidence, honesty about
uncertainty) and an output contract. None of them prescribes a sequence of steps: the model
chooses which tools to call, how often and in what order.
"""
