"""فالح كخدمة ويب: /health و /ask.

التشغيل:  uvicorn service:app
الإعدادات من متغيرات البيئة، ولا شيء مكتوب ثابتًا في الكود.
"""
import os

from fastapi import FastAPI
from pydantic import BaseModel, Field

import tools as T
from faleh import Faleh


class Settings(BaseModel):
    provider: str
    model: str
    status_timeout: float = 1.0
    abstain_below: float = 0.5

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(provider=os.getenv("LLM_PROVIDER", T.PROVIDER), model=os.getenv("LLM_MODEL", T.MODEL),
                   status_timeout=float(os.getenv("FALEH_STATUS_TIMEOUT", "1.0")),
                   abstain_below=float(os.getenv("FALEH_ABSTAIN_BELOW", "0.5")))


class Ask(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    received: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


class Reply(BaseModel):
    answer: str
    kind: str
    citations: list[str]
    abstained: bool
    flags: list[str]
    disclosure: str


def build_assistant(settings: Settings) -> Faleh:
    f = Faleh(provider=settings.provider)
    f.STATUS_TIMEOUT = settings.status_timeout
    f.ABSTAIN_BELOW = settings.abstain_below
    return f


def make_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    assistant = build_assistant(settings)
    app = FastAPI(title="Faleh")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "provider": settings.provider, "model": settings.model}

    @app.post("/ask", response_model=Reply)
    def ask(req: Ask) -> Reply:
        out = assistant.answer(req.text, req.received)
        return Reply(answer=out["answer"], kind=out["kind"], citations=out["citations"], abstained=out["abstained"],
                     flags=out["flags"], disclosure=out["disclosure"])

    return app


app = make_app()
