"""Tests grouped by their implementation owner."""

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from src.utils.environment import (
    DotEnvAccountSource,
    EnvAccountSource,
    account_sort_key,
    get_accounts_from_env,
    load_account_metadata,
    load_accounts,
    parse_account_source,
    parse_dotenv_text,
)


class TestEnvironmentAccounts:
    def test_get_accounts_from_env_filtering(self):
        mock_env = {
            "ACC_PLAYER1": "cookie1",
            "ACC_PLAYER2": "cookie2",
            "NOT_AN_ACC": "something",
            "ACC_EMPTY": "",
            "ACC_WHITESPACE": "   ",
            "OTHER_VAR": "val",
        }
        with patch.dict(os.environ, mock_env, clear=True):
            accounts = get_accounts_from_env()
            assert len(accounts) == 2
            assert "ACC_WHITESPACE" not in accounts


def test_account_sort_key_orders_numbers_naturally():
    names = ["ACC_10", "ACC_2", "ACC_1", "ACC_B", "ACC_a"]
    assert sorted(names, key=account_sort_key) == [
        "ACC_1",
        "ACC_2",
        "ACC_10",
        "ACC_a",
        "ACC_B",
    ]


class TestDotEnvParsing:
    def test_parses_quoted_values_comments_and_export(self):
        text = (
            "# comment\n"
            'ACC_1="cookie one"\n'
            "ACC_2='cookie; two'\n"
            "export ACC_3=cookie3\n"
            "OTHER=ignored\n"
            "ACC_EMPTY=\n"
        )
        assert parse_dotenv_text(text) == {
            "ACC_1": "cookie one",
            "ACC_2": "cookie; two",
            "ACC_3": "cookie3",
        }

    def test_dotenv_source_reads_file_and_missing_file_is_empty(self, tmp_path):
        path = tmp_path / ".env"
        path.write_text('ACC_1="c1"\n', encoding="utf-8")
        assert DotEnvAccountSource(path).load() == {"ACC_1": "c1"}
        assert DotEnvAccountSource(tmp_path / "missing.env").load() == {}

    def test_env_source_is_the_default(self):
        with patch.dict(os.environ, {"ACC_1": "c1"}, clear=True):
            assert isinstance(parse_account_source(None), EnvAccountSource)
            assert load_accounts() == {"ACC_1": "c1"}

    def test_parse_account_source_dotenv_with_path(self, tmp_path, monkeypatch):
        path = tmp_path / "accounts.env"
        path.write_text("ACC_9=c9\n", encoding="utf-8")
        monkeypatch.setenv("ACCOUNTS_SOURCE", f"dotenv:{path}")
        assert load_accounts() == {"ACC_9": "c9"}
        assert isinstance(parse_account_source("env"), EnvAccountSource)

    def test_unknown_source_raises(self):
        with pytest.raises(ValueError, match="Unknown account source"):
            parse_account_source("vault")


class TestAccountMetadata:
    """accounts.meta.json: secret-free notes only; a missing or bad file
    never breaks a run."""

    def test_missing_file_loads_as_empty(self, tmp_path):
        assert load_account_metadata(tmp_path / "nope.json") == {}

    def test_valid_file_is_parsed_and_unknown_fields_dropped(self, tmp_path):
        path = tmp_path / "accounts.meta.json"
        path.write_text(
            json.dumps(
                {
                    "ACC_1": {
                        "display_name": "Chính",
                        "last_rotated": "2026-12-01",
                        "note": "AR 60",
                        "cookie": "must-not-be-kept",
                    },
                    "ACC_2": {"display_name": "Phụ"},
                }
            ),
            encoding="utf-8",
        )
        assert load_account_metadata(path) == {
            "ACC_1": {
                "display_name": "Chính",
                "last_rotated": "2026-12-01",
                "note": "AR 60",
            },
            "ACC_2": {"display_name": "Phụ"},
        }

    def test_malformed_file_loads_as_empty(self, tmp_path):
        path = tmp_path / "accounts.meta.json"
        path.write_text("{not json", encoding="utf-8")
        assert load_account_metadata(path) == {}
        path.write_text(json.dumps(["not", "a", "dict"]), encoding="utf-8")
        assert load_account_metadata(path) == {}

    def test_env_override_selects_the_path(self, tmp_path, monkeypatch):
        path = tmp_path / "meta.json"
        path.write_text(
            json.dumps({"ACC_9": {"display_name": "Chín"}}), encoding="utf-8"
        )
        monkeypatch.setenv("ACCOUNTS_META_PATH", str(path))
        assert load_account_metadata() == {"ACC_9": {"display_name": "Chín"}}

    def test_example_file_parses(self):
        example = Path(__file__).resolve().parents[2] / "accounts.meta.json.example"
        metadata = load_account_metadata(example)
        assert metadata["ACC_1"]["display_name"]
        assert "cookie" not in metadata["ACC_1"]
