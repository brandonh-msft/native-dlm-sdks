import builtins
import json
import threading
import traceback
from collections.abc import Iterator, Mapping, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import ModuleType
from typing import TYPE_CHECKING, cast

import httpx
import pytest

from native_dlm import APIError, Decider, InvalidResponseError, TransportError

if TYPE_CHECKING:
    from azure.core.credentials import TokenCredential


@pytest.mark.parametrize(
    "missing_module", ["azure", "azure.core", "azure.identity", "cryptography"]
)
def test_missing_azure_dependency_guidance(
    monkeypatch: pytest.MonkeyPatch, missing_module: str
) -> None:
    original_import = builtins.__import__
    missing = ModuleNotFoundError("missing dependency", name=missing_module)

    def import_module(
        name: str,
        global_namespace: Mapping[str, object] | None = None,
        local_namespace: Mapping[str, object] | None = None,
        fromlist: Sequence[str] = (),
        level: int = 0,
    ) -> ModuleType:
        if name.startswith("azure"):
            raise missing
        return original_import(name, global_namespace, local_namespace, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", import_module)
    with Decider("https://example.test", "model", api_key="test-key"):
        pass

    credential = cast("TokenCredential", object())
    with pytest.raises(ImportError) as caught:
        Decider("https://example.test", "model", credential=credential)
    if missing_module == "cryptography":
        assert caught.value is missing
    else:
        assert str(caught.value) == "Foundry support requires native-dlm[azure]"
        assert caught.value.__suppress_context__


@pytest.fixture
def local_server() -> Iterator[tuple[str, list[dict[str, object]]]]:
    received: list[dict[str, object]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers["Content-Length"])
            received.append(
                {
                    "path": self.path,
                    "authorization": self.headers["Authorization"],
                    "body": json.loads(self.rfile.read(length)),
                }
            )
            body = json.dumps(
                {
                    "model": "actual-model",
                    "answers": {"decision": {"type": "noul", "noul": 0.98}},
                    "usage": {"input_tokens": 120, "output_tokens": 12},
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", received
        finally:
            server.shutdown()
            thread.join(timeout=5)


def test_real_http_inline_decision(local_server: tuple[str, list[dict[str, object]]]) -> None:
    url, received = local_server
    with Decider(url, "jev-latest", api_key="test-key") as d:
        assert d.decide("Is this billing?", state={"message": "charged twice"}) is True
    assert received == [
        {
            "path": "/v1/systemone",
            "authorization": "Bearer test-key",
            "body": {
                "model": "jev-latest",
                "state": {"message": "charged twice"},
                "questions": {"decision": {"type": "noul", "instructions": "Is this billing?"}},
            },
        }
    ]


@pytest.mark.parametrize("status", [301, 307, 400, 401, 422, 429, 500])
def test_http_errors_do_not_retry_or_expose_body(status: int) -> None:
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            status,
            text="sensitive provider details",
            headers={"Location": "https://other.example.test"},
        )

    with (
        Decider(
            "https://example.test",
            "jev-latest",
            api_key="test-key",
            transport=httpx.MockTransport(handle),
        ) as d,
        pytest.raises(APIError) as caught,
    ):
        d.decide("Billing?", state="")
    assert caught.value.status_code == status
    assert "sensitive" not in str(caught.value)
    assert len(requests) == 1


def test_transport_error_is_explicit_and_sanitized() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("sensitive transport details", request=request)

    with (
        Decider(
            "https://example.test",
            "jev-latest",
            api_key="test-key",
            transport=httpx.MockTransport(handle),
        ) as d,
        pytest.raises(TransportError) as caught,
    ):
        d.decide("Billing?", state="")
    assert "sensitive" not in str(caught.value)


@pytest.mark.parametrize(
    "body",
    [
        b"<html>not JSON</html>",
        b"{}",
        b'{"model":"x","answers":{"wrong":{"type":"noul","noul":1}},'
        b'"usage":{"input_tokens":1,"output_tokens":2}}',
        b'{"model":"x","answers":{"decision":{"type":"noul","noul":1}},'
        b'"usage":{"input_tokens":true,"output_tokens":2}}',
        b'{"model":"x","answers":{"decision":{"type":"noul","noul":1}},'
        b'"usage":{"input_tokens":-1,"output_tokens":2}}',
        b'{"model":"x","answers":{"decision":{"type":"noul","noul":1}}}',
    ],
)
def test_malformed_envelopes(body: bytes) -> None:
    with (
        Decider(
            "https://example.test",
            "jev-latest",
            api_key="test-key",
            transport=httpx.MockTransport(lambda _: httpx.Response(200, content=body)),
        ) as d,
        pytest.raises(InvalidResponseError),
    ):
        d.decide("Billing?", state="")


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp/api",
        "example.test",
        "https://user:password@example.test",
        "https://example.test?api_key=secret",
        "https://example.test#fragment",
    ],
)
def test_reject_ambiguous_or_credential_bearing_urls(url: str) -> None:
    with pytest.raises(ValueError, match="url must"):
        Decider(url, "jev-latest", api_key="test-key")


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan"), True])
def test_reject_unbounded_timeout(timeout: float) -> None:
    with pytest.raises(ValueError, match="timeout must"):
        Decider("https://example.test", "jev-latest", api_key="test-key", timeout=timeout)


def test_close_is_idempotent_and_use_after_close_fails() -> None:
    d = Decider("https://example.test", "jev-latest", api_key="test-key")
    d.close()
    d.close()
    with pytest.raises(RuntimeError, match="closed"):
        d.decide("Billing?", state="")
    with pytest.raises(RuntimeError, match="closed"), d:
        pass


def test_nested_nonfinite_state_never_sends() -> None:
    def handle(_: httpx.Request) -> httpx.Response:
        pytest.fail("invalid inputs must not issue a request")

    with (
        Decider(
            "https://example.test",
            "jev-latest",
            api_key="test-key",
            transport=httpx.MockTransport(handle),
        ) as d,
        pytest.raises(ValueError, match="finite|Out of range float"),
    ):
        d.decide("Billing?", state={"nested": [float("nan")]})


@pytest.mark.parametrize(("api_key", "model"), [("", "jev"), ("key\r\nbad", "jev"), ("key", "")])
def test_reject_empty_configuration(api_key: str, model: str) -> None:
    with pytest.raises(ValueError, match="api_key|model"):
        Decider("https://example.test", model, api_key=api_key)


@pytest.mark.parametrize("api_key", ["secret key", "secret\tkey", "secret\x00key", "secret\u00e9"])
def test_invalid_api_key_is_rejected_without_leaking_it(api_key: str) -> None:
    with pytest.raises(ValueError, match="api_key") as caught:
        Decider("https://example.test", "model", api_key=api_key)
    assert "secret" not in "".join(traceback.format_exception(caught.value))


def test_preserve_encoded_gateway_path() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.raw_path == b"/tenant%2Fgateway/v1/systemone"
        return httpx.Response(
            200,
            json={
                "model": "actual",
                "answers": {"decision": {"type": "noul", "noul": 1}},
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    with Decider(
        "https://example.test/tenant%2Fgateway/",
        "jev-latest",
        api_key="test-key",
        transport=httpx.MockTransport(handle),
    ) as d:
        assert d.decide("Yes?", state="") is True


def test_invalid_url_port_is_a_sanitized_value_error() -> None:
    with pytest.raises(ValueError, match="valid HTTP"):
        Decider("https://example.test:invalid", "jev-latest", api_key="test-key")
