"""The shapes of what the back end answers (ADR 0016).

One module per domain, each named after what the routers there answer; a model is written once and every
endpoint that returns that kind of object refers to it. The routes say ``response_model=...`` and FastAPI
checks every answer against it: a field added, dropped or changed type is a failing test, not a page that
silently loses a block. The same models feed ``/api/openapi.json``, from which the front end's types are
generated (batch F1).

How to add a read endpoint: write its model next to its router's domain module, field order the answer's
key order, and give the route ``response_model``. Do not enumerate a field's values (statuses, kinds) unless
the pages branch on them and the service promises the set: a new kind of run must not be a 500. A field
whose shape is the service's business is ``dict[str, Any]`` and goes on the list below.

Free-form fields, by module (each a ``dict[str, Any]``, or a list of such dictionaries where the service
writes one entry of its own per row):

- ``base.Run.stats``: the counters a run kept; the keys differ by the kind of run. ``base.RunEvent.data``:
  what an event carried. ``base.RunDetail.result``, ``RadarRunDetail.result``: what the run ended with.
- ``base.RadarRun.previous``, ``delta`` and ``brief``: what the scan compared its issue with.
- ``app.collect.schemas.ItemDetail.extra`` (what the source brought that is not a number),
  ``app.collect.schemas.ItemKnowledge.case``
  (a case as the knowledge domain shapes it; the collection must not import knowledge).
- ``knowledge.Proposal.payload``: the plan, by the kind of proposal.
- ``research.TopicVersion.disputes`` and ``open``: kept as the model wrote them. ``research.TopicClaim.change``:
  how a revised statement differs from the one it replaces.
- ``studio.DeckSlide.spec``: what the editor wrote for the renderer (its keys depend on the kind of page).
  ``studio.DeckDetail.theme`` and ``fonts``: what the template carried. ``studio.BriefRow.result``.
- ``me.TrailStep.ref``: what names the stop by its kind. ``me.ChatMessage.meta``: how an answer was made.
"""
