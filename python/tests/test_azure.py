import json
import time

import httpx
import pytest
from azure.core.credentials import AccessToken
from azure.core.exceptions import ClientAuthenticationError

from native_dlm import APIError, AuthenticationError, Choice, Decider, InvalidResponseError


class Credential:
    def __init__(self, *, failure: bool = False, token: str | None = None) -> None:
        self.scopes: list[tuple[str, ...]] = []
        self.closed = False
        self.failure = failure
        self.token = token

    def get_token(self, *scopes: str, **_kwargs: object) -> AccessToken:
        self.scopes.append(scopes)
        if self.failure:
            raise ClientAuthenticationError("sensitive-credential-detail")
        lifetime = 60 if len(self.scopes) == 1 else 3600
        token = self.token if self.token is not None else f"token-{len(self.scopes)}"
        return AccessToken(token, int(time.time()) + lifetime)

    def close(self) -> None:
        self.closed = True


def response(answer: dict[str, object] | None = None) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "microsoft-decision-1.1",
            "answers": {
                "decision": answer if answer is not None else {"type": "noul", "noul": 0.8}
            },
            "usage": {"input_tokens": 10, "output_tokens": 1},
        },
    )


def test_foundry_endpoint_contract_and_original_choice() -> None:
    credential = Credential()
    options = [
        Choice(key="billing", description="Payments"),
        Choice(key="technical", description="Software errors"),
    ]

    def handle(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == (
            "https://foundry.example.test/gateway%2Ftenant/providers/microsoft/v1/systemone"
        )
        assert request.method == "POST"
        assert request.headers["Authorization"] == "Bearer token-1"
        assert "api-key" not in request.headers
        assert json.loads(request.content) == {
            "model": "my-deployment",
            "state": {"ticket": "Charged twice"},
            "questions": {
                "decision": {
                    "type": "choice",
                    "instructions": "Route?",
                    "criteria": {"billing": "Payments", "technical": "Software errors"},
                }
            },
        }
        return response(
            {
                "type": "choice",
                "choice": "billing",
                "confidence": 0.8,
                "probabilities": {"billing": 0.9, "technical": 0.1},
            }
        )

    with Decider(
        "https://foundry.example.test/gateway%2Ftenant/",
        "my-deployment",
        credential=credential,
        transport=httpx.MockTransport(handle),
    ) as d:
        assert credential.scopes == []
        result = d.choose_result("Route?", options, state={"ticket": "Charged twice"})
        assert result.choice is options[0]
        assert result.model == "microsoft-decision-1.1"
    assert credential.scopes == [("https://cognitiveservices.azure.com/.default",)]
    assert not credential.closed


def test_tokens_refresh_before_expiry_and_are_reused_without_closing_credential() -> None:
    credential = Credential()
    authorization: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        authorization.append(request.headers["Authorization"])
        return response()

    d = Decider(
        "https://foundry.example.test",
        "deployment",
        credential=credential,
        transport=httpx.MockTransport(handle),
    )
    with d:
        for _ in range(3):
            assert d.decide("Relevant?", state="context")
    d.close()
    with pytest.raises(RuntimeError, match="closed"):
        d.decide("Relevant?", state="context")
    assert authorization == ["Bearer token-1", "Bearer token-2", "Bearer token-2"]
    assert credential.scopes == [("https://cognitiveservices.azure.com/.default",)] * 2
    assert not credential.closed


def test_credential_failure_is_sanitized_before_http_without_retry() -> None:
    credential = Credential(failure=True)

    def handle(_request: httpx.Request) -> httpx.Response:
        pytest.fail("Authentication failure must not send an HTTP request")

    with Decider(
        "https://foundry.example.test",
        "deployment",
        credential=credential,
        transport=httpx.MockTransport(handle),
    ) as d:
        with pytest.raises(AuthenticationError) as error:
            d.decide("Relevant?", state="sensitive-state")
        assert "sensitive" not in str(error.value)
        assert error.value.__suppress_context__
    assert len(credential.scopes) == 1
    assert not credential.closed


@pytest.mark.parametrize("status", [401, 403, 429])
def test_authentication_status_does_not_replay_paid_decision(status: int) -> None:
    requests = 0

    def handle(_request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(status, text="sensitive-provider-body")

    with (
        Decider(
            "https://foundry.example.test",
            "deployment",
            credential=Credential(),
            transport=httpx.MockTransport(handle),
        ) as d,
        pytest.raises(APIError) as error,
    ):
        d.decide("Relevant?", state="context")
    assert error.value.status_code == status
    assert "sensitive" not in str(error.value)
    assert requests == 1


def test_foundry_uses_shared_strict_response_validation() -> None:
    with (
        Decider(
            "https://foundry.example.test",
            "deployment",
            credential=Credential(),
            transport=httpx.MockTransport(lambda _: response({"type": "noul", "noul": "true"})),
        ) as d,
        pytest.raises(InvalidResponseError),
    ):
        d.decide("Relevant?", state="context")


@pytest.mark.parametrize("token", ["", "Bearer token", "secret\r\nInjected: value", "\u00e9"])
def test_invalid_bearer_token_is_rejected_without_leaking_it(token: str) -> None:
    def handle(_request: httpx.Request) -> httpx.Response:
        pytest.fail("Invalid bearer token must not be sent")

    with (
        Decider(
            "https://foundry.example.test",
            "deployment",
            credential=Credential(token=token),
            transport=httpx.MockTransport(handle),
        ) as d,
        pytest.raises(AuthenticationError, match="invalid bearer token"),
    ):
        d.decide("Relevant?", state="context")


def test_foundry_requires_https_before_acquiring_a_token() -> None:
    credential = Credential()
    with pytest.raises(ValueError, match="HTTPS"):
        Decider("http://foundry.example.test", "deployment", credential=credential)
    assert credential.scopes == []


def test_credential_and_api_key_are_mutually_exclusive() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        Decider("https://example.test", "model", api_key="key", credential=Credential())
    with pytest.raises(ValueError, match="exactly one"):
        Decider("https://example.test", "model")
