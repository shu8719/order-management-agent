"""api を `/api` の下に置く root app。手元ではここが署名つき blob も配る。"""

from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response

from juhacchu.adapters.local import LocalBlobStore


def create_root(api: FastAPI) -> FastAPI:
    root = FastAPI(title="juhacchu", openapi_url=None, docs_url=None, redoc_url=None)
    deps: Any = api.state.deps
    if deps.settings.environment == "local" and isinstance(deps.blobs, LocalBlobStore):
        blobs: LocalBlobStore = deps.blobs

        @root.get("/api/local-blobs/{path:path}")
        def local_blob(path: str, exp: int | None = None, sig: str = "") -> Response:  # pyright: ignore[reportUnusedFunction]
            found = None if exp is None else blobs.read_signed(path, exp, sig)
            if found is None:
                raise HTTPException(status_code=404)
            data, content_type = found
            return Response(content=data, media_type=content_type)

    root.mount("/api", api)
    root.state.api = api
    return root
