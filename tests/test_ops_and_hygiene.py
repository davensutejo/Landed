"""Regression tests for deployment config, eval harness hygiene, HTML links, SQLite WAL, and rate limits."""
from __future__ import annotations

import pathlib
import re
import time
from types import SimpleNamespace as NS

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_docker_compose_is_valid_mapping():
    yaml = pytest.importorskip("yaml")
    parsed = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert isinstance(parsed, dict)
    assert isinstance(parsed.get("services"), dict) and "landed" in parsed["services"]
    assert isinstance(parsed.get("volumes"), dict) and "landed-db" in parsed["volumes"]


def test_run_strong_baseline_imports_and_covers_rates_csv():
    import eval.run_strong_baseline as rsb

    sheet = rsb.rule_sheet()
    assert "EUR 3" in sheet and "EUR 150" in sheet and "12.5%" in sheet


def test_index_html_has_no_broken_anchor_links():
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    ids = set(re.findall(r'id="([^"]+)"', html))
    hrefs = set(re.findall(r'href="#([^"]+)"', html))
    assert not (hrefs - ids), f"Broken anchors in index.html: {sorted(hrefs - ids)}"


def test_sqlite_uses_wal_and_current_user_ignores_expired_sessions(tmp_path, monkeypatch):
    from api import accounts

    monkeypatch.setattr(accounts, "DB_PATH", tmp_path / "wal.sqlite3")
    accounts.init()
    with accounts.db() as con:
        mode = con.execute("PRAGMA journal_mode").fetchone()[0]
        assert str(mode).lower() == "wal"
        now = time.time()
        cur = con.execute(
            "INSERT INTO users(email, pw_salt, pw_hash, consent_at, created_at) VALUES (?,?,?,?,?)",
            ("u@example.com", b"0" * 16, b"1" * 32, now, now),
        )
        uid = cur.lastrowid
        con.execute("INSERT INTO sessions(token_hash, user_id, expires_at) VALUES (?,?,?)",
                    (accounts._token_hash("expired_tok"), uid, now - 60))
        con.execute("INSERT INTO sessions(token_hash, user_id, expires_at) VALUES (?,?,?)",
                    (accounts._token_hash("valid_tok"), uid, now + 3600))

    assert accounts.current_user(NS(cookies={accounts.COOKIE: "expired_tok"})) is None
    user = accounts.current_user(NS(cookies={accounts.COOKIE: "valid_tok"}))
    assert user is not None and user["email"] == "u@example.com"


def test_rate_limiters_stay_bounded_across_many_ips(monkeypatch):
    from api import accounts, main

    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "0")
    monkeypatch.setattr(accounts, "MAX_TRACKED_IPS", 20)
    monkeypatch.setattr(main, "MAX_TRACKED_IPS", 20)
    accounts._attempts.clear()
    main._hits.clear()
    try:
        for i in range(60):
            req = NS(headers={}, client=NS(host=f"10.0.0.{i}"))
            accounts._throttle(req)
            main._rate_limit(req)
        assert len(accounts._attempts) <= 21
        assert len(main._hits) <= 21
    finally:
        accounts._attempts.clear()
        main._hits.clear()


def test_llm_info_reports_provider_without_leaking_key(monkeypatch):
    from api import main

    monkeypatch.setenv("LLM_API_KEY", "sk-secret-value-never-expose")
    monkeypatch.setenv("LLM_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setenv("LLM_MODEL", "deepseek/deepseek-v4.1-flash")
    info = main.llm_info()
    assert info["configured"] is True
    assert info["provider"] == "OpenRouter"
    assert info["model"] == "deepseek/deepseek-v4.1-flash"
    assert "sk-secret" not in str(info)
