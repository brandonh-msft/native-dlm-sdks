import json
import traceback
from dataclasses import dataclass
from typing import TYPE_CHECKING, assert_type, cast

import httpx
import pytest

from native_dlm import Choice, ChoiceResult, Decider, InvalidResponseError

if TYPE_CHECKING:
    from native_dlm.models import State


def response(answer: dict[str, object]) -> dict[str, object]:
    return {
        "model": "jev-resolved",
        "answers": {"decision": answer},
        "usage": {"input_tokens": 120, "output_tokens": 12},
    }


def choice_answer() -> dict[str, object]:
    return {
        "type": "choice",
        "choice": "calm",
        "confidence": 0.7,
        "probabilities": {"angry": 0.15, "calm": 0.8, "excited": 0.05},
    }


def tone_choices() -> list[Choice]:
    return [
        Choice(key="angry", description="Hostile"),
        Choice(key="calm", description="Polite"),
        Choice(key="excited", description="Eager"),
    ]


def score_answer() -> dict[str, object]:
    return {
        "type": "score",
        "score": 1.7,
        "confidence": 0.55,
        "legend": {"0": "Can wait", "1": "This week", "2": "Today"},
        "probabilities": {"0": 0.1, "1": 0.1, "2": 0.8},
    }


def make_decider(answer: dict[str, object]) -> Decider:
    return Decider(
        "https://example.test",
        "jev-latest",
        api_key="test-key",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response(answer))),
    )


def test_choose_request_and_metadata() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == "https://example.test/gateway/v1/systemone"
        assert request.headers["Authorization"] == "Bearer test-key"
        assert request.headers["Content-Type"] == "application/json"
        assert json.loads(request.content) == {
            "model": "jev-latest",
            "state": {"message": "Please help"},
            "questions": {
                "decision": {
                    "type": "choice",
                    "instructions": "Tone?",
                    "criteria": {"angry": "Hostile", "calm": "Polite", "excited": "Eager"},
                }
            },
        }
        return httpx.Response(200, json=response(choice_answer()))

    choices = tone_choices()
    with Decider(
        "https://example.test/gateway/",
        "jev-latest",
        api_key="test-key",
        transport=httpx.MockTransport(handle),
    ) as d:
        result = d.choose_result(
            "Tone?",
            choices,
            state={"message": "Please help"},
        )
    assert result.answer.choice == "calm"
    assert result.choice is choices[1]
    assert result.answer.confidence == 0.7
    assert result.answer.probabilities["calm"] == 0.8
    assert result.model == "jev-resolved"
    assert result.usage.input_tokens == 120


def test_choose_preserves_validated_choice_identity_and_equality() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["questions"]["decision"]["criteria"] == {
            "angry": "Hostile",
            "calm": "Polite",
            "excited": "Eager",
        }
        return httpx.Response(200, json=response(choice_answer()))

    choices = tone_choices()
    with Decider(
        "https://example.test",
        "jev-latest",
        api_key="test-key",
        transport=httpx.MockTransport(handle),
    ) as d:
        value = d.choose("Tone?", choices, state="hello")
    assert_type(value, Choice)
    assert value is choices[1]
    assert value == Choice(key="calm", description="Polite")


@pytest.mark.parametrize("field", ["key", "description"])
@pytest.mark.parametrize("kind", ["mapping", "object"])
@pytest.mark.parametrize("mutation", ["change", "remove"])
def test_choose_rejects_selected_choice_changed_during_request(
    field: str, kind: str, mutation: str
) -> None:
    @dataclass
    class MutableChoice:
        key: str
        description: str

    choice = (
        {"key": "calm", "description": "Polite"}
        if kind == "mapping"
        else MutableChoice(key="calm", description="Polite")
    )

    def handle(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["questions"]["decision"]["criteria"] == {
            "calm": "Polite"
        }
        if isinstance(choice, dict):
            if mutation == "change":
                choice[field] = "private changed value"
            else:
                del choice[field]
        else:
            if mutation == "change":
                setattr(choice, field, "private changed value")
            else:
                delattr(choice, field)
        return httpx.Response(
            200,
            json=response(
                {"type": "choice", "choice": "calm", "confidence": 1, "probabilities": {"calm": 1}}
            ),
        )

    with (
        Decider(
            "https://example.test",
            "jev-latest",
            api_key="test-key",
            transport=httpx.MockTransport(handle),
        ) as d,
        pytest.raises(ValueError, match="Selected choice changed during the request") as caught,
    ):
        d.choose_result("Tone?", [choice], state="")
    assert "private changed value" not in "".join(traceback.format_exception(caught.value))


def test_choose_allows_unselected_choice_changes_and_preserves_selected_mapping() -> None:
    choices = [
        {"key": "angry", "description": "Hostile"},
        {"key": "calm", "description": "Polite"},
        {"key": "excited", "description": "Eager"},
    ]

    def handle(_: httpx.Request) -> httpx.Response:
        choices[0]["description"] = "Changed"
        choices[1]["other"] = "Updated"
        return httpx.Response(200, json=response(choice_answer()))

    with Decider(
        "https://example.test",
        "jev-latest",
        api_key="test-key",
        transport=httpx.MockTransport(handle),
    ) as d:
        assert d.choose_result("Tone?", choices, state="").choice is choices[1]


@pytest.mark.parametrize(
    ("probability", "expected"), [(0, False), (0.49, False), (0.5, True), (1, True)]
)
def test_decide_threshold(probability: float, expected: bool) -> None:
    with make_decider({"type": "noul", "noul": probability}) as d:
        value = d.decide("Billing?", state=["charged twice"])
        result = d.decide_result("Billing?", state="charged twice")
    assert type(value) is bool
    assert value is expected
    assert result.answer.noul == probability


def test_custom_threshold_and_noul_wire_shape() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content) == {
            "model": "jev-latest",
            "state": "help",
            "questions": {"decision": {"type": "noul", "instructions": "Billing?"}},
        }
        return httpx.Response(200, json=response({"type": "noul", "noul": 0.7}))

    with Decider(
        "https://example.test",
        "jev-latest",
        api_key="test-key",
        transport=httpx.MockTransport(handle),
    ) as d:
        assert d.decide("Billing?", state="help", threshold=0.8) is False


def test_score_wire_shape_native_value_and_metadata() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["questions"] == {
            "decision": {
                "type": "score",
                "instructions": "Urgency?",
                "criteria": ["Can wait", "This week", "Today"],
            }
        }
        return httpx.Response(200, json=response(score_answer()))

    with Decider(
        "https://example.test",
        "jev-latest",
        api_key="test-key",
        transport=httpx.MockTransport(handle),
    ) as d:
        value = d.score("Urgency?", ["Can wait", "This week", "Today"], state="help")
        result = d.score_result("Urgency?", ["Can wait", "This week", "Today"], state="help")
    assert type(value) is float
    assert value > 1
    assert result.answer.legend["2"] == "Today"


@pytest.mark.parametrize("threshold", [-0.1, 1.1, float("nan"), float("inf"), True])
def test_invalid_threshold_never_sends(threshold: float) -> None:
    def handle(_: httpx.Request) -> httpx.Response:
        pytest.fail("invalid inputs must not issue a request")

    with (
        Decider(
            "https://example.test",
            "jev-latest",
            api_key="test-key",
            transport=httpx.MockTransport(handle),
        ) as d,
        pytest.raises(ValueError, match="Input should"),
    ):
        d.decide("Billing?", state="", threshold=threshold)


@pytest.mark.parametrize("input_kind", ["state", "prompt", "choice", "rubric", "threshold"])
def test_invalid_request_hides_rejected_values(input_kind: str) -> None:
    marker = "sensitive-private-input"

    def handle(_: httpx.Request) -> httpx.Response:
        pytest.fail("invalid inputs must not issue a request")

    with Decider(
        "https://example.test",
        "jev-latest",
        api_key="test-key",
        transport=httpx.MockTransport(handle),
    ) as d:

        def send_invalid_request() -> None:
            if input_kind == "state":
                d.decide("Billing?", state=cast("State", {marker: object()}))
            elif input_kind == "prompt":
                d.decide(cast("str", {marker: object()}), state="")
            elif input_kind == "choice":
                d.choose(
                    "Pick",
                    [cast("dict[str, str]", {"key": "x", "description": {marker: object()}})],
                    state="",
                )
            elif input_kind == "rubric":
                d.score("Rate", [cast("State", {marker: object()})], state="")
            else:
                d.decide("Billing?", state="", threshold=cast("float", marker))

        with pytest.raises(ValueError, match="Invalid") as caught:
            send_invalid_request()
    assert marker not in "".join(traceback.format_exception(caught.value))
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    assert any(
        word in str(caught.value).lower()
        for word in (input_kind, "instructions", "criteria", "description")
    )


@pytest.mark.parametrize(
    "choices",
    [
        [],
        ["calm"],
        {"calm": "Polite"},
        [{"key": "x"}],
        [{"description": "Context"}],
        [{"key": "x", "description": ""}],
        [{"key": "x", "description": "  "}],
        [{"key": "", "description": "Context"}],
        [{"key": " ", "description": "Context"}],
        [{"key": "x", "description": None}],
        [{"key": "x", "description": 42}],
        [{"key": "x", "description": "First"}, {"key": "x", "description": "Second"}],
    ],
)
def test_invalid_choices(choices: list[dict[str, str]]) -> None:
    def handle(_: httpx.Request) -> httpx.Response:
        pytest.fail("invalid options must not issue a request")

    with (
        Decider(
            "https://example.test",
            "jev-latest",
            api_key="test-key",
            transport=httpx.MockTransport(handle),
        ) as d,
        pytest.raises(ValueError, match="criteria|unique|key|description"),
    ):
        d.choose("Tone?", choices, state="")


@pytest.mark.parametrize("criteria", [[], ["x"] * 11])
def test_invalid_score_rubric(criteria: list[str]) -> None:
    with make_decider(score_answer()) as d, pytest.raises(ValueError, match="criteria"):
        d.score("Urgency?", criteria, state="")


@pytest.mark.parametrize(
    "answer",
    [
        {"type": "noul"},
        {"type": "noul", "noul": "0.98"},
        {"type": "noul", "noul": True},
        {"type": "noul", "noul": -0.1},
        {"type": "noul", "noul": 1.1},
        {"type": "noul", "noul": float("nan")},
        {"type": "choice", "noul": 0.98},
    ],
)
def test_invalid_noul_response(answer: dict[str, object]) -> None:
    # Use raw JSON for the nonfinite case; httpx correctly rejects it as input.
    with (
        Decider(
            "https://example.test",
            "jev-latest",
            api_key="test-key",
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, content=json.dumps(response(answer)))
            ),
        ) as d,
        pytest.raises(InvalidResponseError),
    ):
        d.decide("Billing?", state="")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("choice", "unknown"),
        ("confidence", None),
        ("confidence", True),
        ("probabilities", {"calm": 1}),
        ("probabilities", {"angry": -1, "calm": 1, "excited": 1}),
    ],
)
def test_invalid_choice_response(field: str, value: object) -> None:
    answer = choice_answer()
    if value is None:
        answer.pop(field)
    else:
        answer[field] = value
    with make_decider(answer) as d, pytest.raises(InvalidResponseError):
        d.choose("Tone?", tone_choices(), state="")


def test_choice_must_have_highest_probability() -> None:
    answer = choice_answer()
    answer["probabilities"] = {"angry": 0.8, "calm": 0.15, "excited": 0.05}
    with make_decider(answer) as d, pytest.raises(InvalidResponseError):
        d.choose("Tone?", tone_choices(), state="")


def test_choice_tied_for_highest_preserves_original_object() -> None:
    answer = choice_answer()
    answer["probabilities"] = {"angry": 0.45, "calm": 0.45, "excited": 0.1}
    choices = tone_choices()
    with make_decider(answer) as d:
        assert d.choose_result("Tone?", choices, state="").choice is choices[1]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("score", 3),
        ("score", -1),
        ("legend", None),
        ("legend", {"0": "wrong", "1": "This week", "2": "Today"}),
        ("probabilities", {"0": 0.2, "1": 0.8}),
    ],
)
def test_invalid_score_response(field: str, value: object) -> None:
    answer = score_answer()
    if value is None:
        answer.pop(field)
    else:
        answer[field] = value
    with make_decider(answer) as d, pytest.raises(InvalidResponseError):
        d.score("Urgency?", ["Can wait", "This week", "Today"], state="")


@pytest.mark.parametrize(
    ("requested", "returned"),
    [
        ({"value": 1}, {"value": True}),
        ({"value": True}, {"value": 1}),
        ({"value": 0}, {"value": False}),
        ({"value": False}, {"value": 0}),
        ([{"value": [1]}], [{"value": [True]}]),
        (["low", "high"], ["high", "low"]),
        ({"value": [1]}, {"value": [1, 2]}),
        ({"first": 1}, {"second": 1}),
        ({"value": 1}, [1]),
        ([1], {"value": 1}),
    ],
)
def test_score_rejects_mismatched_json_rubric(requested: "State", returned: "State") -> None:
    answer: dict[str, object] = {
        "type": "score",
        "score": 0,
        "confidence": 1,
        "legend": {"0": returned},
        "probabilities": {"0": 1},
    }
    with make_decider(answer) as d, pytest.raises(InvalidResponseError, match="rubric"):
        d.score_result("Rate", [requested], state="")


@pytest.mark.parametrize(
    ("requested", "returned"),
    [
        (
            {"first": True, "second": [1, None, {"low": False, "high": "yes"}]},
            {"second": [1.0, None, {"high": "yes", "low": False}], "first": True},
        ),
        ([], []),
    ],
)
def test_score_accepts_equivalent_json_rubric(requested: "State", returned: "State") -> None:
    answer: dict[str, object] = {
        "type": "score",
        "score": 0,
        "confidence": 1,
        "legend": {"0": returned},
        "probabilities": {"0": 1},
    }
    with make_decider(answer) as d:
        assert d.score_result("Rate", [requested], state="").answer.score == 0


@pytest.mark.parametrize("count", [1, 255])
def test_choice_cardinality_boundaries(count: int) -> None:
    labels = [str(index) for index in range(count)]
    choices = [Choice(key=key, description=f"Option {key}") for key in labels]
    with make_decider(
        {
            "type": "choice",
            "choice": "0",
            "confidence": 1,
            "probabilities": dict.fromkeys(labels, 1 / count),
        }
    ) as d:
        assert d.choose("Pick", choices, state="") is choices[0]


def test_too_many_choices_never_sends() -> None:
    def handle(_: httpx.Request) -> httpx.Response:
        pytest.fail("invalid inputs must not issue a request")

    with (
        Decider(
            "https://example.test",
            "jev-latest",
            api_key="test-key",
            transport=httpx.MockTransport(handle),
        ) as d,
        pytest.raises(ValueError, match="255"),
    ):
        d.choose(
            "Pick",
            [Choice(key=str(index), description=f"Option {index}") for index in range(256)],
            state="",
        )


@pytest.mark.parametrize("count", [1, 10])
def test_score_cardinality_boundaries(count: int) -> None:
    levels = [str(index) for index in range(count)]
    with make_decider(
        {
            "type": "score",
            "score": 0,
            "confidence": 1,
            "legend": dict(enumerate(levels)),
            "probabilities": {str(index): int(index == 0) for index in range(count)},
        }
    ) as d:
        value = d.score("Rate", levels, state="")
    assert type(value) is float
    assert value == 0


def test_unknown_choice_answer_fields_are_ignored() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["questions"]["decision"]["criteria"] == {
            "billing": "Questions about invoices or refunds"
        }
        return httpx.Response(
            200,
            json=response(
                {
                    "type": "choice",
                    "choice": "billing",
                    "confidence": 1,
                    "probabilities": {"billing": 1},
                    "future_field": "ignored",
                }
            ),
        )

    billing = Choice(key="billing", description="Questions about invoices or refunds")
    with Decider(
        "https://example.test",
        "jev-latest",
        api_key="test-key",
        transport=httpx.MockTransport(handle),
    ) as d:
        assert d.choose("Route", [billing], state=[]) is billing


def test_bare_strings_are_not_score_rubrics() -> None:
    with make_decider(choice_answer()) as d, pytest.raises(ValueError, match="not a string"):
        d.score("Urgency?", "low high", state="")


def test_contextual_choice_returns_original_dictionary() -> None:
    angry = {"key": "angry", "description": "Hostile"}
    calm = {"key": "calm", "description": "Polite"}
    excited = {"key": "excited", "description": "Eager"}

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["state"] == {"message": "Please help"}
        assert body["questions"]["decision"]["criteria"] == {
            "angry": "Hostile",
            "calm": "Polite",
            "excited": "Eager",
        }
        return httpx.Response(200, json=response(choice_answer()))

    with Decider(
        "https://example.test",
        "jev-latest",
        api_key="test-key",
        transport=httpx.MockTransport(handle),
    ) as d:
        chosen = d.choose("Tone?", [angry, calm, excited], state={"message": "Please help"})
    assert chosen is calm
    assert chosen == {"key": "calm", "description": "Polite"}


def test_custom_choice_type_and_detailed_result_preserve_original() -> None:
    @dataclass(frozen=True, slots=True)
    class Tone:
        key: str
        description: str

    calm = Tone(key="calm", description="Polite")
    choices = [
        Tone(key="angry", description="Hostile"),
        calm,
        Tone(key="excited", description="Eager"),
    ]
    with make_decider(choice_answer()) as d:
        selected = d.choose("Tone?", choices, state="hello")
        result = d.choose_result("Tone?", choices, state="hello")
    assert_type(selected, Tone)
    assert_type(result, ChoiceResult[Tone])
    assert selected is calm
    assert selected == Tone(key="calm", description="Polite")
    assert result.choice is calm
    assert result.answer.choice == "calm"
    assert result.answer.confidence == 0.7
    assert result.model == "jev-resolved"
    assert result.usage.input_tokens == 120
