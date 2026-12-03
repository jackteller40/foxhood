"""Traces must never store secrets or contact details, but must keep what's needed to debug a run."""
from agent.tracing import redact, redact_event


def test_scrubs_secrets_emails_phones_and_accounts():
    text = ("key sk-ant-api03-abcdefghijklmnop, url https://api.x.com/v1?api_key=abc123secret&x=1, "
            "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N, "
            "mail jack@example.com, call 845-555-0123, Account number: Z12345678, password=hunter2hunter2")
    out = redact(text)
    for leaked in ("sk-ant-api03", "abc123secret", "eyJhbGci", "jack@example.com", "845-555-0123",
                   "Z12345678", "hunter2hunter2"):
        assert leaked not in out
    assert "x=1" in out


def test_keeps_numbers_tickers_and_token_counts():
    event = {"input": {"ticker": "NVDA", "amount_usd": 5000},
             "output": {"usage": {"input_tokens": 1200, "output_tokens": 300},
                        "text": "NVDA is 41.2% of your $48,210.55 portfolio; market cap 3400000000000"},
             "error": None, "name": "simulate_portfolio_change"}
    assert redact_event(event) == event


def test_secret_fields_are_blanked_by_name():
    assert redact({"email": "a@b.co", "api_key": "x", "nested": [{"password": "p"}]}) == \
        {"email": "[REDACTED]", "api_key": "[REDACTED]", "nested": [{"password": "[REDACTED]"}]}
