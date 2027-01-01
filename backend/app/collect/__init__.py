"""收集 (collect): sources, items, the intake judgement, analysis, ordering and the first half of a scan.

The lowest of the five domains (ADR 0014; `docs/目标结构.md` §1): it may use the base and the tables and, for
now, the few things listed in ``tests/test_architecture.py`` until B5b moves the second half of the scan into
``app/pipeline``. ``router.py`` is its HTTP layer, ``prompts.py`` its prompts, ``schemas.py`` its response models,
the other files its rules.
"""
