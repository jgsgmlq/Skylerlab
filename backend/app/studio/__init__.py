"""成果 (studio): the decks made from a report, the review of a period, and the 成稿 the reader reads on the page.

The fourth of the five domains (ADR 0014; `docs/目标结构.md` §1): it may use the research, knowledge and collect
domains, the tables and the base, and no layer above it. ``slides/`` builds a deck on an uploaded template, one run
per page; ``reviews.py`` writes the review of a period as a run; ``imports.py`` starts the run that reads an imported
成稿 into the tree (the reading itself is ``knowledge/docs.py``); ``docs.py`` lists and reads the 成稿 on the page.
``router.py`` is the HTTP layer, ``prompts.py`` the prompts, ``schemas.py`` the response models. A research report is
written by ``research/report.py``.
"""
