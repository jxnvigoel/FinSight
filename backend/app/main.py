from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import router
from app.config import settings
from app.db.session import init_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="FinSight AI", lifespan=lifespan)


@app.middleware("http")
async def only_our_frontend(request: Request, call_next):
    """Other websites open in the browser can reach localhost too. Turn them away."""
    if not _ours(request):
        return JSONResponse({"detail": "Not allowed from this site"}, 403)
    return await call_next(request)


def _ours(request: Request) -> bool:
    ours = settings.frontend_origins
    origin = request.headers.get("origin")
    if origin:
        return origin in ours
    if request.headers.get("sec-fetch-site") == "cross-site":
        # Page pictures are plain <img> requests: no Origin header, and the browser counts
        # localhost:3000 -> 127.0.0.1:8000 as cross-site. The Referer says which page asked.
        referer = request.headers.get("referer", "")
        return any(referer == o or referer.startswith(o + "/") for o in ours)
    return True


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.frontend_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
app.include_router(router)


@app.get("/health")
def health():
    return {"ok": True}
