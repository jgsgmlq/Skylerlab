"""我的 (me): what belongs to the reader and to no item. The conversations over the library, a card, a 课题, a
report or a 成稿; the explainer of an item and the talk under it; the trails; and the home page's 「今天」.

The last of the five domains (ADR 0014; `docs/目标结构.md` §1): it may use the four domains before it, the tables
and the base, and no layer above it. The reader's marks that sit on an item (seen, starred, the notes) are columns
of the item and stay with the collect domain. ``router.py`` carries the preferences endpoints too: the storage is
the base's (``base/preferences.py``), the page is the reader's. ``router.py`` is the HTTP layer, ``prompts.py`` the
prompts, ``schemas.py`` the response models.
"""
