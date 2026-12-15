from dataclasses import dataclass
from typing import Annotated, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

type State = str | dict[str, JsonValue] | list[JsonValue]
type Probability = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
type Label = Annotated[str, Field(min_length=1)]


class ContractModel(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, allow_inf_nan=False, extra="ignore")


@runtime_checkable
class ChoiceLike(Protocol):
    """An option carrying the key and context used to evaluate it."""

    @property
    def key(self) -> str: ...

    @property
    def description(self) -> str: ...


class Choice(ContractModel):
    """An equality-comparable choice with an explicit description."""

    key: Label
    description: Annotated[str, Field(min_length=1)]

    @field_validator("key", "description")
    @classmethod
    def require_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("choice key and description must not be blank")
        return value


class NoulQuestion(ContractModel):
    type: Literal["noul"] = "noul"
    instructions: str


class ChoiceQuestion(ContractModel):
    type: Literal["choice"] = "choice"
    instructions: str
    criteria: Annotated[dict[Label, State | None], Field(min_length=1, max_length=255)]


class ScoreQuestion(ContractModel):
    type: Literal["score"] = "score"
    instructions: str
    criteria: Annotated[list[State], Field(min_length=1, max_length=10)]


type Question = NoulQuestion | ChoiceQuestion | ScoreQuestion


class SystemOneRequest(ContractModel):
    model: str
    state: State
    questions: dict[str, Question]


class Usage(ContractModel):
    """Token counts reported by the service."""

    input_tokens: Annotated[int, Field(ge=0)]
    output_tokens: Annotated[int, Field(ge=0)]


class NoulAnswer(ContractModel):
    """Probability of yes/true, not a thresholded boolean."""

    type: Literal["noul"]
    noul: Probability


class ChoiceAnswer(ContractModel):
    """Selected label and the service's confidence and probabilities."""

    type: Literal["choice"]
    choice: str
    confidence: Probability
    probabilities: dict[str, Probability]


@dataclass(frozen=True, slots=True)
class ChoiceResult[T]:
    """The original selected object, its wire answer, and response metadata."""

    choice: T
    answer: ChoiceAnswer
    model: str
    usage: Usage


class ScoreAnswer(ContractModel):
    """Expected score on the zero-indexed rubric."""

    type: Literal["score"]
    score: float
    confidence: Probability
    legend: dict[str, State]
    probabilities: dict[str, Probability]


class Evaluation[T: BaseModel](ContractModel):
    """One typed answer with the actual response model and token usage."""

    answer: T
    model: str
    usage: Usage


class SystemOneResponse(ContractModel):
    model: str
    answers: Annotated[dict[str, JsonValue], Field(min_length=1)]
    usage: Usage
