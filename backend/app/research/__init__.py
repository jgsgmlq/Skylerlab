"""课题 (research): Deep Research runs, leads, the 课题 and its 研究现状, and the tools the agent is given.

The third of the five domains (ADR 0014; `docs/目标结构.md` §1): it may use the knowledge and collect domains,
the tables and the base, and no layer above it. ``report.py`` and ``leads.py`` are a research run's own steps;
``topics.py`` is the 课题 and what the reader notes on it; ``synthesis.py`` writes one version of its 研究现状;
``migrate_topics.py`` is history only. ``tools.py`` holds the agent's tools: they read the library and the tree,
the scan's agent, the tutor and the chat use them too, so nobody imports the file: ``app/registration.py``
registers it under ``AGENT_TOOLS`` and ``base.agent.build_tools`` hands it out. ``router.py`` is the HTTP layer,
``prompts.py`` the prompts, ``schemas.py`` the response models. A run from beginning to end, which crosses
domains, is ``pipeline/research.py``.
"""
