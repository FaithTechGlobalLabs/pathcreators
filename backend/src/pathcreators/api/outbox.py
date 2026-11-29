"""No endpoints: this router only plugs the outbox into the API's lifespan (drain once at
start-up, cancel the retry timer at shutdown). See ``pathcreators/outbox/lifespan.py``."""

from fastapi import APIRouter

from pathcreators.outbox.lifespan import outbox_lifespan

router = APIRouter(lifespan=outbox_lifespan)
