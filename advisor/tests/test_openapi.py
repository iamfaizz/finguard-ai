"""Step 1.4: the published OpenAPI spec must document everything the reviewers asked for."""
from app import main

SPEC = main.app.openapi()
CHAT = SPEC["paths"]["/chat"]["post"]
SCHEMAS = SPEC["components"]["schemas"]


def test_bearer_authentication_is_declared_and_required_on_chat():
    scheme = SPEC["components"]["securitySchemes"]["BearerAuth"]
    assert scheme["type"] == "http" and scheme["scheme"] == "bearer" and scheme["bearerFormat"] == "JWT"
    assert CHAT["security"] == [{"BearerAuth": []}]
    # BearerAuth is the canonical OpenAPI declaration; do not also publish
    # the dependency's implementation-level optional Header(...) parameter.
    assert not any(
        parameter.get("in") == "header"
        and parameter.get("name", "").lower() == "authorization"
        for parameter in CHAT.get("parameters", [])
    )
    assert "security" not in SPEC["paths"]["/health"]["get"]


def test_chat_200_documents_json_and_event_stream():
    content = CHAT["responses"]["200"]["content"]
    assert content["application/json"]["schema"]["$ref"].endswith("/ChatResponse")
    assert "text/event-stream" in content and "event: token" in content["text/event-stream"]["example"]


def test_chat_error_responses_are_documented():
    for code in ("401", "422", "429", "503"):
        assert code in CHAT["responses"], code


def test_chat_response_schema_is_complete():
    props = SCHEMAS["ChatResponse"]["properties"]
    assert set(props) == {"answer", "sources", "used_tools", "refused"}
    assert set(SCHEMAS["Source"]["properties"]) >= {"index", "title", "source_url", "as_of", "snippet"}


def test_sse_event_payloads_are_documented():
    assert set(CHAT["x-sse-events"]) == {"token", "sources", "done", "error"}
    assert set(SCHEMAS["TokenEvent"]["properties"]) == {"text"}
    assert set(SCHEMAS["SourcesEvent"]["properties"]) == {"sources"}
    assert set(SCHEMAS["DoneEvent"]["properties"]) == {"refused", "used_tools", "reason"}
    assert set(SCHEMAS["ErrorEvent"]["properties"]) == {"message"}


def test_request_constraints_match_the_code():
    req = SCHEMAS["ChatRequest"]
    assert req["required"] == ["message"]  # history and stream are optional
    props = req["properties"]
    assert props["message"]["minLength"] == 1 and props["message"]["maxLength"] == 500
    assert props["stream"]["default"] is True
    assert props["history"]["maxItems"] == 6
    assert "optional" in props["history"]["description"].lower()
    item = SCHEMAS["HistoryItem"]["properties"]
    assert item["content"]["maxLength"] == 1500 and item["role"]["enum"] == ["user", "assistant"]


def test_health_response_is_documented():
    ref = SPEC["paths"]["/health"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert ref.endswith("/Health") and "llm_configured" in SCHEMAS["Health"]["properties"]