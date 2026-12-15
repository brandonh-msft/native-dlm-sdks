import json
import math
from collections.abc import Callable, Mapping, Sequence
from types import TracebackType
from typing import TYPE_CHECKING, Self

import httpx
from pydantic import TypeAdapter, ValidationError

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
            raise ValueError("url must be a valid HTTP(S) base URL") from None
        if (
            endpoint.scheme not in {"https", "http"}
            or not endpoint.host
            or endpoint.userinfo
            or endpoint.query
            or endpoint.fragment
        ):
            raise ValueError(
                "url must be an HTTP(S) base URL without credentials, query, or fragment"
            )
        if (api_key is None) == (credential is None):
            raise ValueError("provide exactly one of api_key or credential")
        if api_key is not None and (not api_key.strip() or "\r" in api_key or "\n" in api_key):
            raise ValueError("api_key must be a non-empty bearer token without line breaks")
        if credential is not None and endpoint.scheme != "https":
            raise ValueError("Azure credentials require an HTTPS base URL")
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
            raise ImportError("Foundry support requires native-dlm-python[azure]") from None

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
        question = ChoiceQuestion(instructions=prompt, criteria=criteria)
        result = self._evaluate(question, ChoiceAnswer, state)
        if result.answer.choice not in criteria or set(result.answer.probabilities) != set(
            criteria
        ):
            raise InvalidResponseError("Choice labels do not match the requested criteria")
        return ChoiceResult(
            choice=options[result.answer.choice],
            answer=result.answer,
            model=result.model,
            usage=result.usage,
        )

    def decide(self, prompt: str, *, state: State, threshold: float = 0.5) -> bool:
        """Return whether the probability of yes is at least threshold."""
        cutoff = TypeAdapter(Probability).validate_python(threshold, strict=True)
        return self.decide_result(prompt, state=state).answer.noul >= cutoff

    def decide_result(self, prompt: str, *, state: State) -> Evaluation[NoulAnswer]:
        """Return the raw yes/true probability and response metadata."""
        return self._evaluate(NoulQuestion(instructions=prompt), NoulAnswer, state)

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
        question = ScoreQuestion(instructions=prompt, criteria=levels)
        result = self._evaluate(question, ScoreAnswer, state)
        legend = {str(index): level for index, level in enumerate(levels)}
        if (
            not 0 <= result.answer.score <= len(levels) - 1
            or result.answer.legend != legend
            or set(result.answer.probabilities) != set(legend)
        ):
            raise InvalidResponseError("Score or rubric does not match the requested criteria")
        return result

    @staticmethod
    def _describe_choice(choice: object) -> Choice:
        if isinstance(choice, Mapping):
            return Choice.model_validate(choice)
        if isinstance(choice, ChoiceLike):
            return Choice(key=choice.key, description=choice.description)
        raise ValueError("each choice must provide a key and description")

    def _evaluate[T: NoulAnswer | ChoiceAnswer | ScoreAnswer](
        self, question: Question, answer_type: type[T], state: State
    ) -> Evaluation[T]:
        request = SystemOneRequest(model=self._model, state=state, questions={"decision": question})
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
        if (
            not isinstance(token, str)
            or not token
            or any(ord(char) < 33 or ord(char) > 126 for char in token)
        ):
            raise AuthenticationError("Credential returned an invalid bearer token")
        return f"Bearer {token}"
