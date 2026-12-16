import json
import math
from collections.abc import Callable, Mapping, Sequence
from types import TracebackType
from typing import TYPE_CHECKING, Self

import httpx
from pydantic import JsonValue, TypeAdapter, ValidationError

from native_dlm.errors import APIError, AuthenticationError, InvalidResponseError, TransportError
from native_dlm.models import (
    Choice,
    ChoiceAnswer,
    ChoiceLike,
    ChoiceQuestion,
    ChoiceResult,
    Evaluation,
    NoulAnswer,
    NoulQuestion,
    Probability,
    Question,
    ScoreAnswer,
    ScoreQuestion,
    State,
    SystemOneRequest,
    SystemOneResponse,
)

if TYPE_CHECKING:
    from azure.core.credentials import TokenCredential

type ChoiceOption = ChoiceLike | Mapping[str, str]


def _validate_input[T](validate: Callable[[], T], field: str) -> T:
    try:
        return validate()
    except ValidationError:
        pass
    raise ValueError(
        f"Invalid {field}: Input should meet the required type and bounds, with finite numbers"
    )


def _is_bearer_token(token: object) -> bool:
    return isinstance(token, str) and bool(token) and all(33 <= ord(char) <= 126 for char in token)


def _json_equal(
    left: JsonValue | Mapping[str, JsonValue], right: JsonValue | Mapping[str, JsonValue]
) -> bool:
    # Python's bool subclasses int (True == 1), but JSON booleans are not numbers.
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if isinstance(left, Mapping):
        return (
            isinstance(right, Mapping)
            and left.keys() == right.keys()
            and all(_json_equal(value, right[key]) for key, value in left.items())
        )
    if isinstance(left, list):
        return (
            isinstance(right, list)
            and len(left) == len(right)
            and all(_json_equal(a, b) for a, b in zip(left, right, strict=True))
        )
    return left == right


class Decider:
    """Synchronous inline decisions using a System One server base URL."""

    def __init__(
        self,
        url: str,
        model: str,
        *,
        api_key: str | None = None,
        credential: "TokenCredential | None" = None,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        try:
            endpoint = httpx.URL(url)
        except httpx.InvalidURL:
            raise ValueError("url must be a valid HTTPS base URL") from None
        if (
            endpoint.scheme != "https"
            or not endpoint.host
            or endpoint.userinfo
            or endpoint.query
            or endpoint.fragment
        ):
            raise ValueError(
                "url must be an HTTPS base URL without credentials, query, or fragment"
            )
        if (api_key is None) == (credential is None):
            raise ValueError("provide exactly one of api_key or credential")
        if api_key is not None and not _is_bearer_token(api_key):
            raise ValueError("api_key must contain only printable non-space ASCII characters")
        if not model.strip():
            raise ValueError("model must be non-empty")
        if isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be positive and finite")
        self._model = model
        self._bearer_token_provider = (
            self._azure_token_provider(credential) if credential is not None else None
        )
        operation = (
            b"/providers/microsoft/v1/systemone" if credential is not None else b"/v1/systemone"
        )
        self._endpoint = endpoint.copy_with(raw_path=endpoint.raw_path.rstrip(b"/") + operation)
        self._client = httpx.Client(
            headers={"Authorization": f"Bearer {api_key}"} if api_key is not None else {},
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
        )

    @staticmethod
    def _azure_token_provider(credential: "TokenCredential") -> Callable[[], str]:
        try:
            from azure.core.exceptions import AzureError
            from azure.identity import get_bearer_token_provider
        except ModuleNotFoundError as error:
            if error.name not in {"azure", "azure.core", "azure.identity"}:
                raise
            raise ImportError("Foundry support requires native-dlm[azure]") from None

        provider = get_bearer_token_provider(
            credential, "https://cognitiveservices.azure.com/.default"
        )

        def token() -> str:
            try:
                return provider()
            except AzureError:
                raise AuthenticationError("Azure credential could not acquire a token") from None

        return token

    def __enter__(self) -> Self:
        if self._client.is_closed:
            raise RuntimeError("Decider is closed")
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Close the owned HTTP connection pool; safe to call more than once."""
        self._client.close()

    def choose[T: ChoiceOption](self, prompt: str, choices: Sequence[T], *, state: State) -> T:
        """Return the original selected key/description object."""
        return self.choose_result(prompt, choices, state=state).choice

    def choose_result[T: ChoiceOption](
        self, prompt: str, choices: Sequence[T], *, state: State
    ) -> ChoiceResult[T]:
        """Retain the selected object, raw wire answer, and response metadata."""
        options: dict[str, T] = {}
        criteria: dict[str, State | None] = {}
        for choice in choices:
            described = self._describe_choice(choice)
            if described.key in options:
                raise ValueError("choice keys must be unique")
            options[described.key] = choice
            criteria[described.key] = described.description
        question = _validate_input(
            lambda: ChoiceQuestion(instructions=prompt, criteria=criteria),
            "instructions or choice criteria (1-255 choices)",
        )
        result = self._evaluate(question, ChoiceAnswer, state)
        if result.answer.choice not in criteria or set(result.answer.probabilities) != set(
            criteria
        ):
            raise InvalidResponseError("Choice labels do not match the requested criteria")
        if result.answer.probabilities[result.answer.choice] < max(
            result.answer.probabilities.values()
        ):
            raise InvalidResponseError("Selected choice does not have the highest probability")
        selected = options[result.answer.choice]
        if isinstance(selected, Mapping):
            key, description = selected.get("key"), selected.get("description")
        else:
            key = getattr(selected, "key", None)
            description = getattr(selected, "description", None)
        if key != result.answer.choice or description != criteria[result.answer.choice]:
            raise ValueError("Selected choice changed during the request")
        return ChoiceResult(
            choice=selected,
            answer=result.answer,
            model=result.model,
            usage=result.usage,
        )

    def decide(self, prompt: str, *, state: State, threshold: float = 0.5) -> bool:
        """Return whether the probability of yes is at least threshold."""
        cutoff = _validate_input(
            lambda: TypeAdapter(Probability).validate_python(threshold, strict=True), "threshold"
        )
        return self.decide_result(prompt, state=state).answer.noul >= cutoff

    def decide_result(self, prompt: str, *, state: State) -> Evaluation[NoulAnswer]:
        """Return the raw yes/true probability and response metadata."""
        question = _validate_input(lambda: NoulQuestion(instructions=prompt), "instructions")
        return self._evaluate(question, NoulAnswer, state)

    def score(self, prompt: str, criteria: Sequence[State], *, state: State) -> float:
        """Return the expected score on the provided zero-indexed rubric."""
        return self.score_result(prompt, criteria, state=state).answer.score

    def score_result(
        self, prompt: str, criteria: Sequence[State], *, state: State
    ) -> Evaluation[ScoreAnswer]:
        """Score against an ordered rubric and retain metadata."""
        if isinstance(criteria, str):
            raise ValueError("criteria must be an ordered sequence of levels, not a string")
        levels = list(criteria)
        question = _validate_input(
            lambda: ScoreQuestion(instructions=prompt, criteria=levels),
            "instructions or score criteria (1-10 levels)",
        )
        result = self._evaluate(question, ScoreAnswer, state)
        legend = {str(index): level for index, level in enumerate(levels)}
        if (
            not 0 <= result.answer.score <= len(levels) - 1
            or not _json_equal(result.answer.legend, legend)
            or set(result.answer.probabilities) != set(legend)
        ):
            raise InvalidResponseError("Score or rubric does not match the requested criteria")
        return result

    @staticmethod
    def _describe_choice(choice: object) -> Choice:
        if isinstance(choice, Mapping):
            return _validate_input(
                lambda: Choice.model_validate(choice), "choice key or description"
            )
        if isinstance(choice, ChoiceLike):
            return _validate_input(
                lambda: Choice(key=choice.key, description=choice.description),
                "choice key or description",
            )
        raise ValueError("each choice must provide a key and description")

    def _evaluate[T: NoulAnswer | ChoiceAnswer | ScoreAnswer](
        self, question: Question, answer_type: type[T], state: State
    ) -> Evaluation[T]:
        request = _validate_input(
            lambda: SystemOneRequest(
                model=self._model, state=state, questions={"decision": question}
            ),
            "state",
        )
        # Reject nested nonfinite JSON values before Pydantic can serialize them as null.
        body = json.dumps(request.model_dump(mode="python"), allow_nan=False)
        if self._client.is_closed:
            raise RuntimeError("Decider is closed")
        headers = {"Content-Type": "application/json"}
        if self._bearer_token_provider is not None:
            headers["Authorization"] = self._bearer_header(self._bearer_token_provider())
        try:
            response = self._client.post(self._endpoint, content=body, headers=headers)
        except httpx.RequestError:
            raise TransportError("System One request could not complete") from None
        if not response.is_success:
            raise APIError(response.status_code)
        try:
            envelope = SystemOneResponse.model_validate_json(response.content)
            if set(envelope.answers) != {"decision"}:
                raise InvalidResponseError("Response answer names do not match the request")
            answer = answer_type.model_validate(envelope.answers["decision"])
        except ValidationError:
            raise InvalidResponseError("System One returned an invalid response") from None
        return Evaluation(answer=answer, model=envelope.model, usage=envelope.usage)

    @staticmethod
    def _bearer_header(token: object) -> str:
        if not isinstance(token, str) or not _is_bearer_token(token):
            raise AuthenticationError("Credential returned an invalid bearer token")
        return f"Bearer {token}"
