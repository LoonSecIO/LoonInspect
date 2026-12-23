"""The Ask page's words for standing orders, held to what the server can send (#1169).

In English the page shows the server's own sentences. In German it has its own, keyed by the word
sent beside each (`frontend/src/features/ask/ordersCopy.ts`). A word the server gains without its
German would reach a German reader in English, and a sentence whose word is gone would stand for
nothing. The page's sentences also hold numbers the server decides: how often a question is asked,
how long an order, a finding and an answer are kept. This holds both sides together. The page's
source is read as text, as `tests/test_patch_policy_page_words.py` reads its page's. Pure.
"""

from __future__ import annotations

import math
import re
from datetime import timedelta
from pathlib import Path

import pytest

from app.agent import findings, orders, runs
from app.api import agent_orders as routes
from app.core.feature_flags import AGENT_STANDING_ORDERS_FLAG, FEATURE_FLAG_REGISTRY

_ASK = Path(__file__).resolve().parents[3] / "frontend" / "src" / "features" / "ask"
_ORDERS_COPY = (_ASK / "ordersCopy.ts").read_text()
_ASK_COPY = (_ASK / "copy.ts").read_text()
_API = (_ASK / "ordersApi.ts").read_text()
_PARTS = (_ASK / "OrderParts.tsx").read_text()
_USE = (_ASK / "useOrders.ts").read_text()
_OFFERED = (_ASK / "offered.ts").read_text()

LANGUAGES = ("English", "German")
OFFERED = AGENT_STANDING_ORDERS_FLAG in FEATURE_FLAG_REGISTRY


def _language(copy: str, language: str) -> str:
    """One language's object in a copy file: `export const ordersGerman... = {` to its closing brace."""
    [body] = re.findall(rf"^export const \w+{language}(?:: \w+)? = \{{\n(.*?)^\}};$", copy, re.M | re.S)
    return body


def _table(copy: str, language: str, name: str) -> dict[str, str]:
    """A table of sentences by word, `name: { word: "sentence", ... }`."""
    body = _language(copy, language)
    if re.search(rf"^  {name}: \{{\}}", body, re.M):
        return {}
    [block] = re.findall(rf"^  {name}: \{{\n(.*?)^  \}}", body, re.M | re.S)
    found = re.findall(r'^    (\w+):\s*"([^"\n]*)",$', block, re.M)
    assert len(found) == len(re.findall(r"^    \w+:", block, re.M)), f"{name} holds an entry this test cannot read"
    return dict(found)


def _said(language: str, name: str) -> str:
    """The source of one top-level sentence, with what it fills in at run time left out."""
    [source] = re.findall(rf"^  {name}:(.*?)(?=^  (?:\w+:|//)|\Z)", _language(_ORDERS_COPY, language), re.M | re.S)
    return re.sub(r"\$\{[^}]*\}", "", source)


def _numbers(text: str) -> list[int]:
    return sorted(int(number) for number in re.findall(r"\d+", text))


def _listed(source: str, name: str) -> list[str]:
    """The strings of a list or a set the page keeps in code: `const NAME = [...]` or `new Set([...])`."""
    [inside] = re.findall(rf"^const {name}\b[^=]*= (?:new Set\()?\[(.*?)\]", source, re.M | re.S)
    return re.findall(r'"([^"]+)"', inside)


# --- The build offers them, or it does not ------------------------------------------------------------


def test_the_page_shows_standing_orders_exactly_when_the_server_lists_their_switch() -> None:
    says = re.findall(r"^export const STANDING_ORDERS_OFFERED: boolean = (true|false);$", _OFFERED, re.M)
    assert says == ["true" if OFFERED else "false"], "offered.ts and FEATURE_FLAG_REGISTRY disagree"


# --- Every word has its sentence, and no sentence outlives its word ----------------------------------


def test_every_refusal_has_its_german_and_the_page_knows_every_word() -> None:
    own = _table(_ORDERS_COPY, "German", "refusals")
    shared = _listed(_PARTS, "SHARED")
    assert set(own) | set(shared) == set(routes.REFUSALS)
    assert not set(own) & set(shared), "a refusal is worded twice"
    # The shared ones are the Ask page's, whose sentence for each is the server's here too.
    english, german = (_table(_ASK_COPY, language, "refusals") for language in LANGUAGES)
    for word in shared:
        assert english[word] == routes.REFUSALS[word][1] and german[word]
    assert _listed(_API, "FROM_SERVER") == list(routes.REFUSALS)


def test_every_reason_an_order_waits_or_stopped_for_has_its_german() -> None:
    german = _table(_ORDERS_COPY, "German", "reasons")
    assert set(german) == set(orders.REASONS)
    for word, (state, _) in orders.REASONS.items():
        says = "gestoppt" if state == orders.STOPPED else "Pausiert"
        assert says.lower() in german[word].lower(), f"{word} is {state}, and its German does not say so"


def test_every_last_outcome_has_its_german_and_the_page_knows_which_no_run_wrote() -> None:
    assert set(_table(_ORDERS_COPY, "German", "outcomes")) == set(orders.OUTCOMES) == set(_listed(_API, "NO_RUN_WROTE"))
    assert set(_table(_ASK_COPY, "German", "outcomeWords")) == set(runs.LABELS)
    assert not set(orders.OUTCOMES) & set(runs.LABELS)


def test_the_page_reads_every_kind_and_every_how_of_a_finding() -> None:
    assert _listed(_API, "KINDS") == list(findings.KINDS)
    assert _listed(_API, "HOWS") == list(findings.HOWS)


def test_in_english_the_page_holds_only_the_two_sentences_it_shows_before_a_press_word_for_word() -> None:
    page = _table(_ORDERS_COPY, "English", "refusals")
    # While the switch is withheld the server words `orders_off` for that, and the page shows no
    # standing orders. The page keeps the sentence of a build that offers them.
    server = {word: routes.REFUSALS[word][1] for word in ("orders_off", "too_old")}
    if not OFFERED:
        assert server["orders_off"] == "Standing orders are off. This release does not offer them."
        server["orders_off"] = page["orders_off"]
    assert page == server
    assert _table(_ORDERS_COPY, "English", "reasons") == _table(_ORDERS_COPY, "English", "outcomes") == {}


# --- The numbers are the server's ----------------------------------------------------------------------


def test_each_german_sentence_holds_the_numbers_of_the_servers() -> None:
    sentences = {
        "refusals": {word: sentence for word, (_, sentence) in routes.REFUSALS.items()},
        "reasons": {word: sentence for word, (_, sentence) in orders.REASONS.items()},
        "outcomes": orders.OUTCOMES,
    }
    for name, table in sentences.items():
        for word, german in _table(_ORDERS_COPY, "German", name).items():
            assert _numbers(german) == _numbers(table[word]), f"{name}.{word}"


HOURS = orders.INTERVAL // timedelta(hours=1)
LASTS = orders.LIFE // timedelta(days=1)
KEPT_AFTER = orders.KEPT_AFTER // timedelta(days=1)


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_pages_own_sentences_hold_the_servers_numbers(language: str) -> None:
    holds = {
        "keepIntro": [HOURS, LASTS],
        "intro": [HOURS, findings.KEPT],
        "untilOn": [LASTS],
        "overdue": [HOURS],
        "expiredNext": [KEPT_AFTER],
        "stoppedNext": [KEPT_AFTER],
        "renew": [LASTS],
        "answerGone": [runs.RETENTION_DAYS],
    }
    for name, numbers in holds.items():
        assert _numbers(_said(language, name)) == sorted(numbers), f"{language} {name}"
    # No other sentence of the page's own holds a number, so none goes stale unseen. A count's own
    # "one" is written in code (`n === 1`), which is taken out first.
    names = re.findall(r"^  (\w+):", _language(_ORDERS_COPY, language), re.M)
    for name in set(names) - set(holds) - {"refusals", "reasons", "outcomes"}:
        assert _numbers(_said(language, name).replace("n === 1", "")) == [], (
            f"{language} {name} holds a number this test does not know"
        )


def test_the_pages_two_clocks_are_the_servers() -> None:
    minutes = {
        name: math.prod(_numbers(product))
        for name, product in re.findall(r"^export const (\w+) = ((?:\d+ \* )+MINUTE);$", _USE, re.M)
    }
    assert minutes["KEPT_WITHIN"] == orders.KEPT_WITHIN // timedelta(minutes=1)
    assert minutes["ANSWERS_KEPT"] == timedelta(days=runs.RETENTION_DAYS) // timedelta(minutes=1)
