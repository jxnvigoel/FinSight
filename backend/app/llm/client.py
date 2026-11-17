"""One door for every AI call: cache -> Gemini -> Groq, with limits and a log of what was sent."""
import hashlib
import json
import math
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TypeVar

import groq
from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from app.config import settings
from app.db.models import LlmCache, LlmCall
from app.db.session import session

T = TypeVar("T", bound=BaseModel)


class AiUnavailable(Exception):
    """No provider could answer. The message is safe to show to the user."""


class ProviderError(Exception):
    pass


@dataclass
class Answer[T]:
    data: T
    provider: str
    cached: bool


def _today() -> str:
    return datetime.now(UTC).date().isoformat()


class Limiter:
    """Spaces calls out per minute (in memory) and counts them per day (in the database). Where the provider also counts tokens per
    minute, those are kept inside its allowance too. `patience` is how long the caller will wait for room: None waits as long as it takes."""

    def __init__(self, provider: str, rpm: int, rpd: int, tpm: int | None = None):
        self.provider, self.rpm, self.rpd, self.tpm = provider, rpm, rpd, tpm
        self.calls: deque[float] = deque()
        self.spent: deque[list] = deque()      # [when, tokens] of each call in the last minute
        self.lock = threading.Lock()

    def used_today(self) -> int:
        with session() as s:
            return s.query(LlmCall).filter_by(provider=self.provider, day=_today()).count()

    def _wait(self, t: float, tokens: int) -> float:
        """Seconds until there is room for one more call of this size. 0 when there is room now."""
        while self.calls and t - self.calls[0] > 60:
            self.calls.popleft()
        while self.spent and t - self.spent[0][0] > 60:
            self.spent.popleft()
        wait = 60 - (t - self.calls[0]) if len(self.calls) >= self.rpm else 0.0
        if self.tpm:
            over = sum(n for _, n in self.spent) + tokens - self.tpm
            for at, n in self.spent:           # room comes back as the oldest calls pass out of the minute
                if over <= 0:
                    break
                over, wait = over - n, max(wait, 60 - (t - at))
        return wait

    def acquire(self, tokens: int = 0, patience: float | None = None) -> list:
        if self.used_today() >= self.rpd:
            raise ProviderError(f"{self.provider}: daily limit of {self.rpd} requests reached")
        if self.tpm and tokens > self.tpm:
            raise ProviderError(f"{self.provider}: this request is too long for the {self.tpm} tokens a minute it allows")
        waited = 0.0
        while True:
            with self.lock:
                t = time.monotonic()
                wait = self._wait(t, tokens)
                if wait <= 0:
                    self.calls.append(t)
                    self.spent.append(mine := [t, tokens])
                    return mine
            if patience is not None and waited + wait > patience:
                raise ProviderError(f"{self.provider}: limit per minute reached. Try again in {math.ceil(wait)}s")
            time.sleep(nap := max(wait, 0.1))
            waited += nap


limiters = {
    "gemini": Limiter("gemini", settings.gemini_rpm, settings.gemini_rpd),
    "groq": Limiter("groq", settings.groq_rpm, settings.groq_rpd, settings.groq_tpm),
}


def _timeout(images: list[bytes]) -> int:
    """Reading page pictures takes a provider long; a text answer that has not come in a minute is not coming."""
    return settings.ai_timeout_seconds if images else min(settings.ai_text_timeout_seconds, settings.ai_timeout_seconds)


def _gemini(prompt: str, images: list[bytes], schema: dict) -> tuple[str, int | None, int | None]:
    client = genai.Client(
        api_key=settings.gemini_api_key,
        http_options=types.HttpOptions(timeout=_timeout(images) * 1000),
    )
    r = client.models.generate_content(
        model=settings.gemini_model,
        contents=[*(types.Part.from_bytes(data=i, mime_type="image/png") for i in images), prompt],
        config=types.GenerateContentConfig(
            temperature=0, response_mime_type="application/json", response_json_schema=schema
        ),
    )
    u = r.usage_metadata
    return r.text or "", u and u.prompt_token_count, u and u.candidates_token_count


def _groq(prompt: str, images: list[bytes], schema: dict) -> tuple[str, int | None, int | None]:
    client = groq.Groq(api_key=settings.groq_api_key, timeout=_timeout(images), max_retries=0)
    r = client.chat.completions.create(
        model=settings.groq_model,
        temperature=0,
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}},
    )
    u = r.usage
    return r.choices[0].message.content or "", u and u.prompt_tokens, u and u.completion_tokens


PROVIDERS = {"gemini": _gemini, "groq": _groq}


def model_of(provider: str) -> str:
    return settings.gemini_model if provider == "gemini" else settings.groq_model


def has_key(provider: str) -> bool:
    return bool(settings.gemini_api_key if provider == "gemini" else settings.groq_api_key)


# A provider that turned the key or the account away, and what it said. It is not asked again in this run: asking again cannot help,
# and every try would send the question out for nothing. A connection test that passes, or a restart, clears it.
refused: dict[str, str] = {}
REFUSAL = re.compile(r"\b(?:401|403)\b|PERMISSION_DENIED|permission_denied|UNAUTHENTICATED|[Ii]nvalid API [Kk]ey|invalid_api_key|API key not valid")


BUSY = re.compile(r"\b503\b|UNAVAILABLE|overloaded|high demand")
SLOW = re.compile(r"\b504\b|DEADLINE_EXCEEDED|[Tt]imed out|[Tt]imeout")
LIMIT = re.compile(r"\b429\b|[Rr]ate limit|RESOURCE_EXHAUSTED|limit per minute|daily limit")
AGAIN = re.compile(r"(?:try again|retry) in (?:(\d+)h)?(?:(\d+)m)?\s*([\d.]+)\s*s", re.I)
DAILY = re.compile(r"per day|PerDay|daily limit|requests for today", re.I)

# A provider that said it is overloaded, or let the waiting time run out, is left alone for a while when another one can take the question:
# asking it every time would send the reader's text out for nothing and keep them waiting. Seconds of rest after each.
REST_BUSY, REST_SLOW = 120, 300
WAIT_FOR_LIMIT = 60     # the longest wait a background job makes when a provider says when its limit frees up
resting: dict[str, float] = {}
# A provider that said its allowance for the day is used up, and when it is free again. Until then it is not asked at all:
# the answer would be the same, and every try would send the reader's pages out for nothing.
spent: dict[str, float] = {}
# Both hold times of the clock on the wall (time.time), not of the steady one the per-minute limits count with: the steady clock stops
# while a laptop sleeps, so after a night with the lid shut "free again in 51 minutes" would still be shown, and still be obeyed.


def rested(provider: str) -> bool:
    return time.time() >= resting.get(provider, 0)


def out_for_today(provider: str) -> bool:
    return time.time() < spent.get(provider, 0)


def _again(msg: str) -> float | None:
    """The seconds a provider asks to wait before the next try, when it names them: "Please try again in 16.2s", "retry in 1h59.9s"."""
    m = AGAIN.search(msg)
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + float(m.group(3)) if m else None


def _span(seconds: float) -> str:
    """A wait in the unit a person would say it in."""
    if seconds < 90:
        return f"about {math.ceil(seconds)} seconds"
    if seconds < 5400:
        return f"about {round(seconds / 60)} minutes"
    return f"about {round(seconds / 3600)} hours"


def _spent_words(provider: str) -> str:
    return f"{provider.capitalize()}'s free allowance for today is used up; it is free again in {_span(spent[provider] - time.time())}."


def _plain(error: str) -> str:
    """One provider's failure as a sentence for the screen, without codes and wrapping."""
    provider, _, msg = error.partition(": ")
    name = provider.capitalize()
    if REFUSAL.search(msg):
        return f"{name} turned the key down: {_said(msg)}"
    if "daily limit" in msg:
        return f"{name} has had all its requests for today (the limit set in .env)."
    if "too long for" in msg:
        return f"The text is too long for {name}."
    if LIMIT.search(msg):
        wait = _again(msg)
        if DAILY.search(msg):
            return f"{name}'s free allowance for today is used up" + (f"; it is free again in {_span(wait)}." if wait else ".")
        return f"{name}'s limit per minute is used up" + (f"; it is free again in {_span(wait)}." if wait else "; try again in a minute.")
    if BUSY.search(msg):
        return f"{name} is overloaded right now."
    if SLOW.search(msg):
        return f"{name} did not answer in time."
    if "expected shape" in msg:
        return f"{name}'s answer was not in the form asked for."
    said = _said(msg.split(": ", 1)[-1])
    return f"{name} gave an error: {said}" + ("" if said.endswith((".", "!", "?")) else ".")


def _said(msg: str) -> str:
    """The provider's own sentence out of an error, without the wrapping: "The Gemini API free tier is not available for this project."."""
    m = re.search(r"""['"]message['"]:\s*['"](.+?)(?:['"]\s*[,}]|$)""", msg)
    text = (m.group(1) if m else msg).strip()
    return re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0][:200]


def usable(provider: str) -> bool:
    return has_key(provider) and provider not in refused


def available() -> bool:
    return settings.ai_enabled and (usable("gemini") or usable("groq"))


def refusal() -> str | None:
    """What to tell the reader when every key that is set was turned away. None when a provider can still be used, or no key is set."""
    turned = [f"{p.capitalize()} turned the key in .env down: {refused[p]}" for p in PROVIDERS if has_key(p) and p in refused]
    return " ".join(turned) if turned and not any(usable(p) for p in PROVIDERS) else None


def why_not() -> str | None:
    """Why the AI cannot run, in words for the screen. None when it can."""
    if available():
        return None
    return "AI is switched off in .env (AI_ENABLED=false)." if not settings.ai_enabled else refusal() or "No AI key is set. Add GEMINI_API_KEY or GROQ_API_KEY to the .env file."


def _redact(msg: str) -> str:
    """An error fit to keep and show: no key, no account or project id, and short. What kind of limit was hit is said far into a
    provider's message, so that part is kept even when the rest is cut."""
    for k in (settings.gemini_api_key, settings.groq_api_key):
        if k:
            msg = msg.replace(k, "[key]")
    msg = re.sub(r"\b(org_|projects?/)[\w-]+", r"\1[id]", msg)
    if len(msg) <= 300:
        return msg
    tail = " ".join(m.group(0) for m in (re.search(r"[^.\n*]*(?:per day|per minute)[^.\n]*\.", msg, re.I), AGAIN.search(msg)) if m)
    return msg[:300] + (f" … {tail.strip()}"[:260] if tail else "")


def _size(prompt: str) -> int:
    """About how many tokens a text question and its answer will take. On the high side: a provider counts its own way."""
    return int(len(prompt) / 3.2) + 1200


def _attempt(provider: str, prompt: str, images: list[bytes], out: type[T], *, task, sent, document_id, patience: float | None = None) -> T:
    mine = limiters[provider].acquire(_size(prompt), patience)
    call = dict(day=_today(), provider=provider, model=model_of(provider), task=task, sent=sent, document_id=document_id)
    try:
        text, tin, tout = PROVIDERS[provider](prompt, images, out.model_json_schema())
    except Exception as e:  # SDKs raise many types; all of them mean "try the next option"
        msg = _redact(f"{type(e).__name__}: {e}")
        if REFUSAL.search(msg):
            refused[provider] = _said(msg)
        elif LIMIT.search(msg) and DAILY.search(msg):
            spent[provider] = time.time() + (_again(msg) or 3600)
        elif BUSY.search(msg) or SLOW.search(msg):
            resting[provider] = time.time() + (REST_BUSY if BUSY.search(msg) else REST_SLOW)
        with session() as s:
            s.add(LlmCall(**call, ok=False, error=msg))
        raise ProviderError(f"{provider}: {msg}") from e
    refused.pop(provider, None)
    resting.pop(provider, None)
    spent.pop(provider, None)
    if tin is not None:
        mine[1] = tin + (tout or 0)            # what it really took, now that the provider has counted
    try:
        data = out.model_validate_json(text)
        err = None
    except ValidationError as e:
        data, err = None, f"Answer did not match the expected shape ({e.error_count()} problems)"
    with session() as s:
        s.add(LlmCall(**call, ok=err is None, error=err, tokens_in=tin, tokens_out=tout))
    if data is None:
        raise ProviderError(f"{provider}: {err}")
    return data


def _key(task: str, prompt: str, out: type[BaseModel], images: list[bytes]) -> str:
    h = hashlib.sha256(json.dumps([task, prompt, out.model_json_schema()], sort_keys=True).encode())
    for i in images:
        h.update(hashlib.sha256(i).digest())
    return h.hexdigest()


def cached(task: str, prompt: str, out: type[T], images: list[bytes] | None = None) -> Answer[T] | None:
    """An earlier answer to exactly this question, if there is one. Nothing is sent anywhere."""
    with session() as s:
        hit = s.get(LlmCache, _key(task, prompt, out, images or []))
        return Answer(out.model_validate_json(hit.response), hit.provider, True) if hit else None


def ask(task: str, prompt: str, out: type[T], *, sent: str, images: list[bytes] | None = None,
        document_id: int | None = None, fresh: bool = False, patience: float | None = None) -> Answer[T]:
    """Ask the AI for JSON shaped like `out`. `sent` describes, in plain words, what leaves the laptop.
    `patience` is how many seconds a reader at the screen will wait for a provider's limit to free up; None (a background job) waits it out."""
    if not settings.ai_enabled:
        raise AiUnavailable("AI is switched off in .env (AI_ENABLED=false).")
    images = images or []
    key = _key(task, prompt, out, images)
    if not fresh and (hit := cached(task, prompt, out, images)):
        return hit

    gemini_can = usable("gemini") and not out_for_today("gemini")
    groq_fits = not images and len(prompt) / 3.5 < settings.groq_max_input_tokens
    groq_can = usable("groq") and groq_fits and not out_for_today("groq")
    plan = []
    if gemini_can and (rested("gemini") or not groq_can):
        plan += ["gemini", "gemini"]  # one retry
    if groq_can:
        plan += ["groq"]
    if gemini_can and "gemini" not in plan:
        plan += ["gemini"]            # it asked for a rest a moment ago: only if Groq cannot answer either
    if not plan:
        gone = [_spent_words(p) for p in PROVIDERS if usable(p) and out_for_today(p)]
        if usable("groq") and not groq_fits:      # Groq is there, but this step is not one it can take
            raise AiUnavailable("This step needs Gemini because it sends page images or a long text, and "
                                + (_spent_words("gemini") if usable("gemini") and out_for_today("gemini")
                                   else f"Gemini turned the key down: {refused['gemini']}" if "gemini" in refused and has_key("gemini") else "no Gemini key is set."))
        if gone:
            raise AiUnavailable("AI could not answer. " + " ".join(gone))
        raise AiUnavailable(refusal() or "No AI key is set. Add GEMINI_API_KEY or GROQ_API_KEY to the .env file.")
    errors: list[str] = []
    for provider in plan:
        if provider in refused or any(e.startswith(provider) and (LIMIT.search(e) or "API key" in e) for e in errors):
            continue  # asking again straight away cannot help
        if any(e.startswith(provider) and BUSY.search(e) for e in errors) and any(p != provider for p in plan):
            continue  # the service says it is overloaded, and another one is at hand: go there instead of waiting on this one
        if any(e.startswith(provider) and SLOW.search(e) for e in errors):
            continue  # it took the whole waiting time and gave nothing: a second wait of the same length is not worth the reader's time
        data = None
        for second in (False, True):
            try:
                data = _attempt(provider, prompt, images, out, task=task, sent=sent, document_id=document_id, patience=patience)
                break
            except ProviderError as e:
                errors.append(str(e))
                wait = _again(str(e)) if LIMIT.search(str(e)) else None
                if second or wait is None or wait > (WAIT_FOR_LIMIT if patience is None else patience):
                    break
                time.sleep(wait + 0.5)    # the provider said when its limit frees up, and it is soon: wait that long, once
        if data is None:
            continue
        with session() as s:
            s.merge(LlmCache(key=key, provider=provider, model=model_of(provider), response=data.model_dump_json()))
        return Answer(data, provider, False)
    raise AiUnavailable("AI could not answer. " + " ".join(dict.fromkeys(map(_plain, errors))))
