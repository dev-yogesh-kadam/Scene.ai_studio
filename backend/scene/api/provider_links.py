"""The providers' links (provider_links.py): /p/<token>/<name> opens one job's input file, without signing in, while
the job is queued or running and at most provider_links.LIFE after it was first sent. Every refusal is the same 404,
which says nothing about why."""

import mimetypes

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse

from .. import provider_links
from ..db import as_everyone, offload
from ..references import REFERENCES, kept_reference
from ..security import client_address
from .deps import limited

router = APIRouter(tags=["provider links"])
GONE = "This link doesn't open anything. It may have run out."


def _opened(request, token):
    """The path of the file a link opens, or None."""
    said = provider_links.read(token)
    if not said:
        return None
    job_id, name = said
    with as_everyone():
        row = request.app.state.db.one("SELECT id, status FROM jobs WHERE id = ?", (job_id,))
    store = request.app.state.storage
    if not row or row["status"] not in provider_links.OPEN_STATES or not kept_reference(store, name):
        return None
    return job_id, name, store.path(REFERENCES, name)


@router.api_route("/p/{token}/{shown}", methods=["GET", "HEAD"], include_in_schema=False,
                  dependencies=[limited("provider-link", 120, 60, by="address")])
async def provider_file(token: str, shown: str, request: Request):
    found = await offload(_opened, request, token)
    if not found:
        raise HTTPException(404, GONE)
    job_id, name, path = found
    if not path.is_file():
        raise HTTPException(404, GONE)
    if request.method == "GET":
        print("Job {}: its file {} was fetched through its link by {}.".format(job_id, name, client_address(request)))
    kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=kind, headers={"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex, nofollow",
                                                        "Referrer-Policy": "no-referrer"})


@router.get("/robots.txt", include_in_schema=False)
async def robots():
    """Some providers fetch a link only where robots.txt lets them (OpenRouter: Muse Video 2): the links are allowed,
    as everything else already was (the studio had no robots.txt)."""
    return PlainTextResponse("User-agent: *\nAllow: /p/\n")
