"""知识 (knowledge): the signal gate, extraction, filing, cases, 过时, tidying, the tree and what the reader
changes on it.

The second-lowest of the five domains (ADR 0014; `docs/目标结构.md` §1): it may use the collect domain, the
tables and the base, and no layer above it. ``nodes.py`` holds the tree's words and places and is the one file
every other file may import; on it stand ``extract.py`` (抽取), ``filing.py`` (归类和导语), ``cases.py`` (which
cases are practice), ``stale.py`` (过时 and the signal), ``tidy.py`` (the round of tidying after a scan),
``tree.py`` (what the pages read) and ``reader.py`` (what the reader changes). ``signal.py`` is the gate a paper
or a repository passes before a model call, ``taxonomy.py`` the designed top of the tree, ``docs.py`` a 成稿
read into the tree. ``router.py`` is the HTTP layer, ``prompts.py`` the prompts, ``schemas.py`` the response
models. The pages of a 成稿 are in ``services/docs.py`` until B8.
"""
