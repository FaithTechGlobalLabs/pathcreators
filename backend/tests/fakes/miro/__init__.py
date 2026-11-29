"""A fake Miro REST API v2 for tests and the local dev stack (E08.S1). It never talks to Miro.

Only the endpoints PathCreators uses are implemented: copy a board from a template, read, list
and update boards (sharing policy), create and read frames, list items. Their JSON follows the
public reference; fields we couldn't confirm are marked "confirm at go-live" in ``shapes.py``.

- ``state``    in-memory model: one Miro team, boards and items, the app's token, credits,
               injected faults, and a log of every call
- ``shapes``   REST JSON built from the state
- ``server``   ``create_app()``: the FastAPI app (REST under ``/v2``, test controls under
               ``/_fake``)
- ``testing``  ``FakeMiro.create()`` (in-process, a ``MiroClient`` on an ASGI transport) and
               ``running_fake_miro()`` (a real HTTP server on 127.0.0.1)
- ``__main__`` ``uv run python -m tests.fakes.miro --port 59411``: serve it for the local stack

Test controls (not Miro): ``GET /_fake/boards`` lists boards; ``POST
/_fake/boards/{id}/visitor/sticky_notes`` is someone with the link and no Miro account adding a
sticky note, allowed only while anyone with the link can edit (A-6).
"""

from tests.fakes.miro.state import FakeMiroState
from tests.fakes.miro.testing import FakeMiro, running_fake_miro

__all__ = ["FakeMiro", "FakeMiroState", "running_fake_miro"]
