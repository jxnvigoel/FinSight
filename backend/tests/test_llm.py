"""The one door for AI calls: a provider that turns the key away is not asked again, the next one answers, and the screen is told why.
Stand-in providers only: nothing is sent anywhere."""
import json

import pytest
from pydantic import BaseModel

from app.config import settings
from app.db.models import LlmCache, LlmCall
from app.db.session import session
from app.llm import client as llm

TASK = "Test of the AI door"
DENIED = ("403 PERMISSION_DENIED. {'error': {'code': 403, 'message': 'The Gemini API free tier is not available for this project. To use the Gemini API, "
          "please set up billing to upgrade to the paid tier.', 'status': 'PERMISSION_DENIED'}}")


class Sum(BaseModel):
    answer: int


@pytest.fixture
def door(client, monkeypatch):
    """Both keys set, Gemini turning every call away and Groq answering. Counts who was asked."""
    asked = {"gemini": 0, "groq": 0}

    def gemini(prompt, images, schema):
        asked["gemini"] += 1
        raise RuntimeError(DENIED)

    def groq(prompt, images, schema):
        asked["groq"] += 1
        return json.dumps({"answer": 5}), 10, 2

    monkeypatch.setattr(settings, "ai_enabled", True)
    monkeypatch.setattr(settings, "gemini_api_key", "g-key")
    monkeypatch.setattr(settings, "groq_api_key", "q-key")
    monkeypatch.setitem(llm.PROVIDERS, "gemini", gemini)
    monkeypatch.setitem(llm.PROVIDERS, "groq", groq)
    monkeypatch.setattr(llm, "refused", {})
    monkeypatch.setattr(llm, "resting", {})
    monkeypatch.setattr(llm, "spent", {})
    for lim in llm.limiters.values():
        lim.calls.clear(), lim.spent.clear()
    yield asked
    for lim in llm.limiters.values():
        lim.calls.clear(), lim.spent.clear()
    with session() as s:   # leave no trace: other tests check that the real log of outgoing requests is empty
        s.query(LlmCall).filter_by(task=TASK).delete()
        s.query(LlmCall).filter_by(task="Connection test").delete()
        s.query(LlmCache).delete()


def ask(prompt="2 + 3"):
    return llm.ask(TASK, prompt, Sum, sent="a sum")


def test_a_provider_that_turns_the_key_away_is_asked_once_and_then_left_alone(door, client):
    first = ask()
    assert (first.data.answer, first.provider) == (5, "groq") and door == {"gemini": 1, "groq": 1}       # no second try at Gemini: the answer would be the same
    assert llm.refused == {"gemini": "The Gemini API free tier is not available for this project."}       # the provider's own sentence, without the wrapping
    second = ask("3 + 2")
    assert second.provider == "groq" and door == {"gemini": 1, "groq": 2}                                 # Gemini is not sent the next question at all
    assert llm.available() and llm.why_not() is None and llm.refusal() is None                            # Groq still works, so the AI can run
    status = {p["name"]: p for p in client.get("/api/ai/status").json()["providers"]}
    assert status["gemini"]["refused"] == "The Gemini API free tier is not available for this project." and status["groq"]["refused"] is None


def test_when_every_key_is_turned_away_the_reader_is_told_which_and_why(door, monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "")
    with pytest.raises(llm.AiUnavailable, match="AI could not answer"):
        ask()
    assert door["gemini"] == 1 and not llm.available()
    said = "Gemini turned the key in .env down: The Gemini API free tier is not available for this project."
    assert llm.refusal() == llm.why_not() == said
    with pytest.raises(llm.AiUnavailable, match="Gemini turned the key in .env down"):                    # asked again: nothing is sent, and the reason is given
        ask("4 + 1")
    assert door["gemini"] == 1
    monkeypatch.setattr(settings, "gemini_api_key", "")                                                   # the key is taken out: it is simply "no key" again
    assert llm.why_not() == "No AI key is set. Add GEMINI_API_KEY or GROQ_API_KEY to the .env file." and llm.refusal() is None


def test_a_step_groq_cannot_take_says_that_gemini_turned_the_key_down(door):
    ask()
    with pytest.raises(llm.AiUnavailable, match="needs Gemini because it sends page images or a long text, and Gemini turned the key down: The Gemini API free tier"):
        llm.ask(TASK, "read this page", Sum, sent="a page picture", images=[b"png"])
    assert door == {"gemini": 1, "groq": 1}


def test_a_passing_connection_test_brings_a_provider_back_and_other_errors_do_not_bench_it(door, client, monkeypatch):
    ask()
    assert "gemini" in llm.refused
    monkeypatch.setitem(llm.PROVIDERS, "gemini", lambda prompt, images, schema: (json.dumps({"answer": 5}), 10, 2))
    assert client.post("/api/ai/test/gemini").json() == {"ok": True} and llm.refused == {}                # the key was fixed: Gemini is used again
    assert ask("6 - 1").provider == "gemini"

    tries = []

    def busy(prompt, images, schema):
        tries.append(prompt)
        raise RuntimeError("503 UNAVAILABLE. The model is overloaded, request 4031")
    monkeypatch.setitem(llm.PROVIDERS, "gemini", busy)
    llm.limiters["gemini"].calls.clear()               # stand-in calls reach no service, so they must not wait on the real per-minute allowance
    assert ask("7 - 2").provider == "groq" and llm.refused == {} and len(tries) == 1                      # a busy service is not a refusal, and with Groq at hand it is not waited on
    assert ask("8 - 3").provider == "groq" and len(tries) == 1                                            # and it is left to rest: the next question is not sent to it at all
    llm.resting.clear()                                                                                   # the rest is over
    assert ask("8 - 4").provider == "groq" and len(tries) == 2                                            # so it is tried again
    monkeypatch.setattr(settings, "groq_api_key", "")
    with pytest.raises(llm.AiUnavailable, match="AI could not answer. Gemini is overloaded right now."):
        ask("9 - 4")
    assert len(tries) == 4                                                                                # with nowhere else to go it is asked even while resting, and the one retry is made


def test_a_resting_provider_is_the_last_resort_not_the_first(door, monkeypatch):
    order = []
    monkeypatch.setitem(llm.PROVIDERS, "gemini", lambda prompt, images, schema: order.append("gemini") or (json.dumps({"answer": 5}), 10, 2))

    def limited(prompt, images, schema):
        order.append("groq")
        raise RuntimeError("Error code: 429 - {'error': {'message': 'Rate limit reached for model on tokens per minute (TPM): Limit 8000, Used 6322, Requested 3838. Please try again in 4m16.2s.'}}")
    monkeypatch.setitem(llm.PROVIDERS, "groq", limited)
    llm.resting["gemini"] = llm.time.time() + 100
    assert ask().provider == "gemini" and order == ["groq", "gemini"]                                     # Groq first; when it cannot answer, the resting one is still asked
    assert "gemini" not in llm.resting                                                                    # it answered, so its rest is over
    assert ask("1 + 4").provider == "gemini" and order == ["groq", "gemini", "gemini"]


def test_a_provider_that_runs_out_the_clock_is_not_waited_on_twice(door, monkeypatch):
    tries = []

    def slow(prompt, images, schema):
        tries.append(prompt)
        raise RuntimeError("504 DEADLINE_EXCEEDED. {'error': {'code': 504, 'message': 'Deadline expired before operation could complete.'}}")
    monkeypatch.setitem(llm.PROVIDERS, "gemini", slow)
    monkeypatch.setattr(settings, "groq_api_key", "")
    with pytest.raises(llm.AiUnavailable, match="Gemini did not answer in time."):
        ask()
    assert len(tries) == 1 and not llm.rested("gemini")


def test_a_short_wait_named_by_the_provider_is_made_once(door, monkeypatch):
    naps, calls = [], []
    monkeypatch.setattr(llm.time, "sleep", naps.append)
    monkeypatch.setattr(settings, "gemini_api_key", "")

    def groq(prompt, images, schema):
        calls.append(prompt)
        if len(calls) == 1:
            raise RuntimeError("Error code: 429 - {'error': {'message': 'Rate limit reached on tokens per minute (TPM): Limit 8000, Used 6322, Requested 3838. Please try again in 16.2s. Need more tokens?'}}")
        return json.dumps({"answer": 5}), 10, 2
    monkeypatch.setitem(llm.PROVIDERS, "groq", groq)
    assert llm.ask(TASK, "2 + 3", Sum, sent="a sum", patience=20).provider == "groq" and naps == [16.7] and len(calls) == 2

    calls.clear(), naps.clear()                                                                           # a reader who will wait 10 seconds is not kept 16: told when to come back
    with pytest.raises(llm.AiUnavailable, match="Groq's limit per minute is used up; it is free again in about 17 seconds."):
        llm.ask(TASK, "2 + 4", Sum, sent="a sum", patience=10)
    assert naps == [] and len(calls) == 1


QUOTA = ("429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your plan and billing details. For more information on this error, "
         "head to: https://aistudio.google.com/docs/rate-limits. To monitor your current usage, head to: https://aistudio.google.com/rate-limit. \\n* Quota exceeded for metric: "
         "generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 20, model: gemini-4-hydrogen, description: Generate content requests per day limit exceeded on Free Tier. "
         "See https://aistudio.google.com/docs/rate-limits.\\nPlease retry in 1h59.951446226s.', 'status': 'RESOURCE_EXHAUSTED', 'details': [{'quotaId': "
         "'GenerateRequestsPerDayPerProjectPerModel-FreeTier', 'location': 'projects/123456789'}]}}")


def test_a_days_allowance_that_is_used_up_is_not_asked_for_again_until_it_is_back(door, client, monkeypatch):
    tries = []

    def used_up(prompt, images, schema):
        tries.append(len(images))
        raise RuntimeError(QUOTA)
    monkeypatch.setitem(llm.PROVIDERS, "gemini", used_up)
    assert ask().provider == "groq" and len(tries) == 1 and llm.out_for_today("gemini")
    assert ask("1 + 4").provider == "groq" and len(tries) == 1                                            # not asked again: the answer would be the same
    with pytest.raises(llm.AiUnavailable) as e:                                                           # a step only Gemini can take is not sent out for nothing either
        llm.ask(TASK, "read this page", Sum, sent="a page picture", images=[b"png"])
    assert str(e.value) == "This step needs Gemini because it sends page images or a long text, and Gemini's free allowance for today is used up; it is free again in about 61 minutes." and len(tries) == 1
    status = {p["name"]: p for p in client.get("/api/ai/status").json()["providers"]}
    assert status["gemini"]["spent"] == "Gemini's free allowance for today is used up; it is free again in about 61 minutes." and status["groq"]["spent"] is None
    with session() as s:                                                                                  # what is kept says which limit it was, and names no project
        kept = s.query(LlmCall).filter_by(task=TASK, provider="gemini", ok=False).one().error
    assert "per day limit exceeded on Free Tier." in kept and "retry in 1h59.951446226s" in kept and "123456789" not in kept and len(kept) < 600
    log = next(c for c in client.get("/api/ai/log").json() if c["task"] == TASK and c["provider"] == "gemini")
    assert log["why"] == "Gemini's free allowance for today is used up; it is free again in about 61 minutes." and log["ok"] is False

    monkeypatch.setattr(settings, "groq_api_key", "")                                                     # with Groq gone too, the reader is told when to come back
    with pytest.raises(llm.AiUnavailable, match="AI could not answer. Gemini's free allowance for today is used up; it is free again in about 61 minutes."):
        ask("2 + 2")
    assert len(tries) == 1
    llm.spent["gemini"] = llm.time.time() - 1                                                             # the allowance is back
    monkeypatch.setitem(llm.PROVIDERS, "gemini", lambda prompt, images, schema: (json.dumps({"answer": 5}), 10, 2))
    assert ask("2 + 1").provider == "gemini" and llm.spent == {}


def test_a_wait_runs_out_while_the_laptop_sleeps(door, client, monkeypatch):
    """A provider's wait is counted on the clock on the wall. The steady clock stops while a laptop sleeps: counted on that one,
    "free again in 61 minutes" would still be shown, and Gemini still not asked, the morning after the lid was shut."""
    wall = [1_800_000_000.0]
    monkeypatch.setattr(llm.time, "time", lambda: wall[0])
    answers = iter([RuntimeError(QUOTA), RuntimeError("503 UNAVAILABLE. The model is overloaded.")])

    def gemini(prompt, images, schema):
        e = next(answers, None)
        if e:
            raise e
        return json.dumps({"answer": 5}), 10, 2
    monkeypatch.setitem(llm.PROVIDERS, "gemini", gemini)

    def shown():
        return next(p for p in client.get("/api/ai/status").json()["providers"] if p["name"] == "gemini")["spent"]
    assert ask().provider == "groq" and llm.out_for_today("gemini")
    wall[0] += 3000                                                # 50 minutes on: the steady clock has not moved, the wall clock has
    assert llm.out_for_today("gemini") and shown() == "Gemini's free allowance for today is used up; it is free again in about 11 minutes."
    wall[0] += 8 * 3600                                            # a night with the lid shut
    assert not llm.out_for_today("gemini") and shown() is None
    assert ask("1 + 4").provider == "groq" and not llm.rested("gemini")           # asked again, and overloaded this time: it rests
    wall[0] += llm.REST_BUSY + 1
    assert llm.rested("gemini") and ask("3 + 2").provider == "gemini" and llm.resting == {} and llm.spent == {}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        return self.t

    def sleep(self, n):
        self.t += n


def test_tokens_a_minute_are_kept_inside_the_allowance(door, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(llm.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(llm.time, "sleep", clock.sleep)
    lim = llm.Limiter("groq", rpm=10, rpd=100, tpm=8000)
    first = lim.acquire(3000)
    clock.t += 20
    lim.acquire(3000)
    assert clock.t == 1020                                         # 6,000 of 8,000: both go at once
    with pytest.raises(llm.ProviderError, match="limit per minute reached. Try again in 40s"):
        lim.acquire(3000, patience=20)                             # the third must wait for the first to pass out of the minute: 40 seconds, more than this reader will wait
    lim.acquire(3000, patience=45)
    assert clock.t == 1060                                         # one who will wait gets it the moment there is room
    with pytest.raises(llm.ProviderError, match="too long"):
        lim.acquire(9000)                                          # more than a whole minute's allowance: waiting cannot help
    clock.t += 30                                                  # second 1090: only the 3,000 of second 1060 is still inside the minute
    mine = lim.acquire(1000)
    assert clock.t == 1090 and first[1] == 3000
    mine[1] = 4500                                                 # the provider counted more than the guess: its figure is the one that holds the next call back
    lim.acquire(2000)                                              # 3,000 + 4,500 + 2,000 is over: waits until the 3,000 of second 1060 is a minute old
    assert clock.t == 1120


@pytest.mark.parametrize(("error", "plain"), [
    ("gemini: ServerError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing high demand. Spikes in demand are usually temporary.'}}", "Gemini is overloaded right now."),
    ("gemini: ServerError: 504 DEADLINE_EXCEEDED. {'error': {'code': 504, 'message': 'Deadline expired before operation could complete.'}}", "Gemini did not answer in time."),
    ("groq: RateLimitError: Error code: 429 - {'error': {'message': 'Rate limit reached for model `m` on tokens per minute (TPM): Limit 8000, Used 6322, Requested 3838. Please try again in 16.2s.'}}",
     "Groq's limit per minute is used up; it is free again in about 17 seconds."),
    ("groq: RateLimitError: Error code: 429 - {'error': {'message': 'Rate limit reached'}}", "Groq's limit per minute is used up; try again in a minute."),
    ("groq: limit per minute reached. Try again in 40s", "Groq's limit per minute is used up; it is free again in about 40 seconds."),
    ("gemini: ClientError: " + QUOTA, "Gemini's free allowance for today is used up; it is free again in about 61 minutes."),
    ("groq: RateLimitError: Error code: 429 - {'error': {'message': 'Rate limit reached on tokens per day (TPD): Limit 200000. Please try again in 2h3m10.5s.'}}",
     "Groq's free allowance for today is used up; it is free again in about 2 hours."),
    ("gemini: daily limit of 100 requests reached", "Gemini has had all its requests for today (the limit set in .env)."),
    ("groq: Answer did not match the expected shape (2 problems)", "Groq's answer was not in the form asked for."),
    ("gemini: ClientError: 403 PERMISSION_DENIED. {'error': {'code': 403, 'message': 'Your project has been denied access.'}}", "Gemini turned the key down: Your project has been denied access."),
    ("groq: APIConnectionError: Connection error.", "Groq gave an error: Connection error."),
])
def test_a_failure_is_told_in_plain_words(error, plain):
    assert llm._plain(error) == plain


@pytest.mark.parametrize(("error", "refusal"), [
    ("ClientError: 403 PERMISSION_DENIED. {'error': {'code': 403, 'message': 'Your project has been denied access.'}}", "Your project has been denied access."),
    ("AuthenticationError: Error code: 401 - {'error': {'message': 'Invalid API Key', 'type': 'invalid_request_error', 'code': 'invalid_api_key'}}", "Invalid API Key"),
    ("ClientError: 400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'API key not valid. Please pass a valid API key.'}}", "API key not valid."),
    ("RateLimitError: Error code: 429 - {'error': {'message': 'Rate limit reached for model'}}", None),
    ("ServerError: 503 UNAVAILABLE. request id 14031", None),
    ("ReadTimeout: timed out", None),
])
def test_which_errors_count_as_a_refusal(error, refusal):
    assert (llm._said(error) if llm.REFUSAL.search(error) else None) == refusal
