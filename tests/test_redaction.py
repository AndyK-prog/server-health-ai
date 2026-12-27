from app.redaction import redact_sensitive


def test_url_credentials_and_secret_are_redacted():
    result = redact_sensitive(
        "https://user:password@example.test/api?key=secret-value",
        ["secret-value"],
    )
    assert result == "https://[скрыто]@example.test/api?key=[скрыто]"
