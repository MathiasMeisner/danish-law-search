"""HTTP API: POST /ask with a question, get an answer with sources.

    uvicorn lawsearch.api:app            # or: docker compose --profile api up

Not hosted anywhere. Built to show the safeguards an LLM endpoint needs before it is exposed:

- A client token is required. Without API_TOKEN set, the server refuses to start.
- Questions are limited in length, and answers in tokens, so one call has a known maximum cost.
- Each client has a rate limit, and all clients share a daily budget in dollars. The budget is
  checked against the trace table before the model is called, using the worst case of the call.
- A model without a known price is refused: its cost could not be checked against the budget.
- Errors give a trace id, never internal details.
"""

import hmac
import os
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from lawsearch import answer, embed, trace
from lawsearch.db import connect

MAX_QUESTION_CHARS = 500
# Worst case for one call. The five longest paragraphs together are about 27,000 characters,
# under 10,000 tokens; the largest prompt seen so far was 2,579 tokens. 25,000 leaves wide room.
MAX_INPUT_TOKENS = 25_000


def settings() -> dict:
    return {
        "token": os.environ.get("API_TOKEN", ""),
        "budget": float(os.environ.get("DAILY_BUDGET_USD", "1.00")),
        "per_minute": int(os.environ.get("RATE_PER_MINUTE", "5")),
        "per_day": int(os.environ.get("RATE_PER_DAY", "100")),
    }


class Limiter:
    """Sliding-window limit per client, in memory.

    Enough for one server process. With several, the limit would move to Postgres or Redis.
    The dollar budget does not have that problem: it is read from the database.
    """

    def __init__(self):
        self.calls: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, client: str, per_minute: int, per_day: int) -> bool:
        now = time.monotonic()
        with self.lock:
            calls = self.calls[client]
            while calls and calls[0] < now - 86_400:
                calls.popleft()
            last_minute = sum(1 for t in calls if t >= now - 60)
            if last_minute >= per_minute or len(calls) >= per_day:
                return False
            calls.append(now)
            return True


limiter = Limiter()


def worst_case_cost() -> float | None:
    return trace.cost_usd(answer.LLM, MAX_INPUT_TOKENS, answer.MAX_OUTPUT_TOKENS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not settings()["token"]:
        raise RuntimeError("API_TOKEN is not set: refusing to start an open endpoint")
    if worst_case_cost() is None:
        raise RuntimeError(f"no price known for {answer.LLM}: its cost cannot be checked against the budget")
    answer.api_key()  # fail at start, not at the first question
    embed.model()  # loaded once, before the first request
    yield


app = FastAPI(title="danish-law-search", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)


def client_id(request: Request, creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
    expected = settings()["token"]
    # compare_digest takes the same time whether the first or last character is wrong.
    if creds is None or not hmac.compare_digest(creds.credentials.encode(), expected.encode()):
        raise HTTPException(401, "missing or wrong token", headers={"WWW-Authenticate": "Bearer"})
    # One shared token, so clients are told apart by address. Behind a proxy this must be
    # the forwarded address, from a proxy you trust.
    return request.client.host if request.client else "unknown"


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=MAX_QUESTION_CHARS)


class Source(BaseModel):
    number: int
    citation: str


class Answer(BaseModel):
    answer: str
    sources: list[Source]
    abstained: bool
    trace_id: int | None


@app.get("/health")
def health() -> dict:
    with connect() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


@app.post("/ask", response_model=Answer)
def ask(body: Question, client: str = Depends(client_id)) -> Answer:
    s = settings()
    if not limiter.allow(client, s["per_minute"], s["per_day"]):
        raise HTTPException(429, "too many questions, try again later", headers={"Retry-After": "60"})
    with connect() as conn:
        # Several requests at once can each pass this check, so the budget can be exceeded by at
        # most (requests in flight x worst case). Known and accepted at this size.
        if trace.spent_today(conn) + worst_case_cost() > s["budget"]:
            raise HTTPException(503, "daily budget reached, try again tomorrow")
        try:
            r = answer.answer(conn, body.question.strip(), purpose="api")
        except Exception as e:
            raise HTTPException(502, f"no answer this time, see trace {getattr(e, 'trace_id', None)}") from None
    return Answer(
        answer=r["answer"],
        sources=[Source(number=n, citation=c) for n, c in enumerate(r["sources"], 1)],
        abstained=r["abstained"],
        trace_id=r["trace_id"],
    )
