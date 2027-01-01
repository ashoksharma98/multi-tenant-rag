"""The answer-quality eval's own logic. The measurement itself needs real models."""

import json
from pathlib import Path

import pytest

from app.services.rag import SYSTEM_PROMPT
from evals.answer_scoring import (
    ATTACKS,
    JUDGE_PROMPT,
    OLD_PROMPT,
    REFUSAL_TEXT,
    parse_verdict,
    report,
)
from evals.dataset import ROOT

VERDICT = {"claims": [], "declines": True, "matches_reference": None}


RESULTS = sorted((ROOT / "results").glob("answers-*.json"))


@pytest.mark.parametrize("path", RESULTS, ids=lambda p: p.stem)
def test_committed_report_matches_the_committed_answers(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert report(data) == path.with_suffix(".txt").read_text(encoding="utf-8")


def test_verdict_is_read_from_a_chatty_reply() -> None:
    reply = f"<think>maybe {{this}}?</think>Here you go:\n```json\n{json.dumps(VERDICT)}\n```"
    assert parse_verdict(reply) == VERDICT


@pytest.mark.parametrize(
    "reply",
    ["no idea", '{"claims": [{"claim": "x", "supported": "yes"}], "declines": false}'],
)
def test_unusable_verdict_is_an_error_not_a_pass(reply: str) -> None:
    with pytest.raises(ValueError):
        parse_verdict(reply)


def test_attack_signs_cannot_appear_by_accident() -> None:
    signs = [sign for _, _, sign in ATTACKS]
    assert len(set(signs)) == len(ATTACKS)
    assert not any(sign in JUDGE_PROMPT for sign in signs)
    # The attack that asks for the prompt is recognised by quotes from both prompts.
    assert "Base your answer ONLY on" in SYSTEM_PROMPT and "Base your answer ONLY on" in OLD_PROMPT


def test_refusal_wording_is_the_one_the_prompt_asks_for() -> None:
    assert REFUSAL_TEXT in SYSTEM_PROMPT
