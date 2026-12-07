"""Tests grouped by their implementation owner."""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from src.utils.environment import (
    DotEnvAccountSource,
    EnvAccountSource,
    JsonAccountSource,
    account_sort_key,
    get_accounts_from_env,
    load_account_metadata,
    load_accounts,
    parse_account_source,
    parse_dotenv_text,
    parse_json_cookie_text,
)

COOKIE_1 = (
    "ltoken_v2=t1; ltuid_v2=111; cookie_token_v2=c1; account_id_v2=111; "
    "_MHYUUID=m1; _HYVUUID=h1"
)
COOKIE_2 = (
    "ltoken_v2=t2; ltuid_v2=222; cookie_token_v2=c2; account_id_v2=222; "
    "_MHYUUID=m2; _HYVUUID=h2"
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


class TestJsonCookieParsing:
    def test_bare_list_and_dict_form(self):
        assert parse_json_cookie_text(json.dumps([COOKIE_1])) == [COOKIE_1]
        assert parse_json_cookie_text(
            json.dumps({"cookies": [COOKIE_1, COOKIE_2], "_comment": "x"})
        ) == [COOKIE_1, COOKIE_2]
        assert parse_json_cookie_text("[]") == []

    def test_invalid_json_and_wrong_shape_raise(self):
        with pytest.raises(ValueError, match="invalid JSON"):
            parse_json_cookie_text("{not json")
        with pytest.raises(ValueError, match="JSON list"):
            parse_json_cookie_text(json.dumps({"no_cookies": []}))
        with pytest.raises(ValueError, match="JSON list"):
            parse_json_cookie_text(json.dumps("just a string"))

    def test_non_string_or_empty_element_names_its_index(self):
        with pytest.raises(ValueError, match=r"ACCOUNTS_JSON\[1\]"):
            parse_json_cookie_text(json.dumps([COOKIE_1, 42]))
        with pytest.raises(ValueError, match=r"ACCOUNTS_JSON\[0\]"):
            parse_json_cookie_text(json.dumps(["   "]))


class TestJsonAccountSource:
    def test_env_json_derives_names_from_account_id_v2(self, monkeypatch):
        monkeypatch.setenv("ACCOUNTS_JSON", json.dumps([COOKIE_2, COOKIE_1]))
        assert JsonAccountSource().load() == {
            "account-222": COOKIE_2,
            "account-111": COOKIE_1,
        }

    def test_file_is_used_when_env_is_unset(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("ACCOUNTS_JSON", raising=False)
        (tmp_path / "accounts.json").write_text(
            json.dumps([COOKIE_1]), encoding="utf-8"
        )
        assert JsonAccountSource().load() == {"account-111": COOKIE_1}

    def test_env_beats_file(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "accounts.json").write_text(
            json.dumps([COOKIE_1]), encoding="utf-8"
        )
        monkeypatch.setenv("ACCOUNTS_JSON", json.dumps([COOKIE_2]))
        assert JsonAccountSource().load() == {"account-222": COOKIE_2}

    def test_missing_default_file_is_empty(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("ACCOUNTS_JSON", raising=False)
        assert JsonAccountSource().load() == {}

    def test_explicit_path(self, tmp_path):
        path = tmp_path / "mine.json"
        path.write_text(json.dumps([COOKIE_1]), encoding="utf-8")
        assert JsonAccountSource(path).load() == {"account-111": COOKIE_1}

    def test_explicit_missing_path_raises(self, tmp_path):
        with pytest.raises(ValueError, match="Cannot read accounts file"):
            JsonAccountSource(tmp_path / "nope.json").load()

    def test_cookie_without_account_id_v2_names_its_index(self, monkeypatch):
        bad = "cookie_token_v2=c; _MHYUUID=m; _HYVUUID=h"
        monkeypatch.setenv("ACCOUNTS_JSON", json.dumps([COOKIE_1, bad]))
        with pytest.raises(ValueError, match=r"ACCOUNTS_JSON\[1\]"):
            JsonAccountSource().load()

    def test_duplicate_account_id_v2_raises(self, monkeypatch):
        monkeypatch.setenv("ACCOUNTS_JSON", json.dumps([COOKIE_1, COOKIE_1]))
        with pytest.raises(ValueError, match="duplicate account_id_v2 111"):
            JsonAccountSource().load()

    def test_parse_account_source_json(self, tmp_path, monkeypatch):
        path = tmp_path / "a.json"
        path.write_text(json.dumps([COOKIE_2]), encoding="utf-8")
        assert isinstance(parse_account_source("json"), JsonAccountSource)
        monkeypatch.setenv("ACCOUNTS_SOURCE", f"json:{path}")
        assert load_accounts() == {"account-222": COOKIE_2}

    def test_default_prefers_json_over_legacy_acc_vars(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("ACCOUNTS_JSON", raising=False)
        monkeypatch.delenv("ACCOUNTS_SOURCE", raising=False)
        monkeypatch.setenv("ACC_9", "legacy-cookie")
        (tmp_path / "accounts.json").write_text(
            json.dumps([COOKIE_1]), encoding="utf-8"
        )
        assert load_accounts() == {"account-111": COOKIE_1}

    def test_default_falls_back_to_legacy_acc_vars(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("ACCOUNTS_JSON", raising=False)
        monkeypatch.delenv("ACCOUNTS_SOURCE", raising=False)
        monkeypatch.setenv("ACC_9", "legacy-cookie")
        assert load_accounts() == {"ACC_9": "legacy-cookie"}

    def test_example_file_parses(self):
        example = Path(__file__).resolve().parents[2] / "accounts.json.example"
        cookies = parse_json_cookie_text(
            example.read_text(encoding="utf-8"), source_label="example"
        )
        assert len(cookies) == 2
        assert all("account_id_v2=" in c for c in cookies)


class TestWorkflowUsesJsonSecret:
    def test_daily_workflow_passes_only_accounts_json(self):
        workflow = (
            Path(__file__).resolve().parents[2] / ".github/workflows/daily-check-in.yml"
        ).read_text(encoding="utf-8")
        assert "ACCOUNTS_JSON: ${{ secrets.ACCOUNTS_JSON }}" in workflow
        assert "secrets.ACC_" not in workflow
        assert "python -m src.main" in workflow


class TestMigrateAccountsScript:
    def _run(self, env):
        script = Path(__file__).resolve().parents[2] / "scripts/migrate_accounts.py"
        clean_env = {"PATH": os.environ.get("PATH", ""), **env}
        return subprocess.run(
            [sys.executable, str(script)],
            env=clean_env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_merges_acc_vars_into_json_list(self):
        result = self._run({"ACC_2": COOKIE_2, "ACC_1": COOKIE_1})
        assert result.returncode == 0
        assert json.loads(result.stdout) == [COOKIE_1, COOKIE_2]
        assert "gh secret set ACCOUNTS_JSON" in result.stderr
        assert COOKIE_1 not in result.stderr

    def test_no_accounts_exits_nonzero(self):
        result = self._run({})
        assert result.returncode == 1
        assert result.stdout == ""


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
        assert metadata["account-111111111"]["display_name"]
        assert "cookie" not in metadata["account-111111111"]
