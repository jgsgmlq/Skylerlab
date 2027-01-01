"""收集 (collect): sources, items, the intake judgement, analysis, ordering and the first half of a scan.

The lowest of the five domains (ADR 0014; `docs/目标结构.md` §1): it may use the base and the tables and no
layer above it. The second half of a scan crosses domains, so it is in ``app/pipeline``, which calls the first
half here. ``router.py`` is its HTTP layer, ``prompts.py`` its prompts, ``schemas.py`` its response models,
``library.py`` the library's queries, the other files its rules.
"""
