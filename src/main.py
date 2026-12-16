"""Main entry point - HoYoLab Auto Check-in & Redeem Code Tool"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import UTC, datetime

from src.account_sources import (
    account_sort_key,
    load_account_metadata,
    load_accounts,
)
from src.api.checkin import run_checkin_for_account
from src.api.client import HttpSession, create_session
from src.api.cookie_validation import check_cookie
from src.api.redeem_exchange import run_redeem_for_account
from src.api.redeem_fetch import fetch_cdkeys
from src.api.roles import fetch_all_uids
from src.config import (
    KNOWN_NON_FATAL_REDEEM_RETCODES,
    SYSTEM_MESSAGES,
)
from src.job_summary import write_job_summary
from src.known_outcomes import KnownOutcomesStore
from src.logger import execution_context, log_error
from src.models.account import Account
from src.models.game import Game
from src.models.results import (
    RUN_MODES,
    AccountUids,
    AccountValidationResult,
    CheckinResult,
    CheckinResults,
    CookieValidationResult,
    ProviderResult,
    RedeemResult,
    RedemptionData,
    RedemptionResults,
    RunMode,
    iter_redeem_results,
)
from src.run_result import build_run_result, write_run_result
from src.sanitize import mask_sensitive, redact_sensitive


async def validate_accounts(
    session: HttpSession,
    accounts: list[Account],
    metadata: dict[str, dict[str, str]] | None = None,
) -> AccountValidationResult:
    """Validate tất cả cookies song song.

    Cookie hỏng thật (invalid_credentials) bị loại. Khi chỉ không kiểm tra được
    (mạng/5xx/timeout) account vẫn được chạy tiếp: check-in tự phát hiện cookie
    hỏng, còn bỏ qua sẽ làm mất cả ngày điểm danh. Lỗi vẫn được báo (exit 1).
    ``metadata`` (từ accounts.meta.json) chỉ thêm ghi chú con người đọc được
    vào lỗi cookie hết hạn — tên hiển thị, lần đổi cookie cuối — không chứa
    secret và không đổi hành vi.
    """
    meta = metadata or {}

    async def check_one(account: Account) -> CookieValidationResult:
        # One account's unexpected crash must not take the other
        # accounts' check-in down with it; it degrades to the same
        # check_failed path as a transport outage.
        try:
            return await check_cookie(session, account)
        except Exception:
            return CookieValidationResult(
                valid=False,
                status="check_failed",
                email_mask=None,
                error=SYSTEM_MESSAGES["ERR_UNKNOWN_SECURE"],
            )

    results = await asyncio.gather(*(check_one(account) for account in accounts))

    valid_accounts = []
    errors = []
    email_masks: dict[str, str | None] = {}
    for account, result in zip(accounts, results, strict=True):
        email_masks[account.name] = result.get("email_mask")
        if result["valid"]:
            valid_accounts.append(account)
        else:
            error_text = result["error"] or SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"]
            if result.get("status") == "invalid_credentials":
                # check_cookie already says the cookie is expired; add the
                # human note (whose account, last rotation) when known.
                note = meta.get(account.name, {})
                hint = " · ".join(
                    part
                    for part in (
                        note.get("display_name", ""),
                        (
                            f"đổi cookie lần cuối {note['last_rotated']}"
                            if note.get("last_rotated")
                            else ""
                        ),
                    )
                    if part
                )
                if hint:
                    error_text = f"{error_text} ({hint})"
            errors.append(f"{account.name} · {error_text}")
            if result.get("status") == "check_failed":
                valid_accounts.append(account)

    return AccountValidationResult(valid_accounts, errors, email_masks)


async def run_checkin(
    session: HttpSession,
    accounts: list[Account],
) -> CheckinResults:
    """Chạy check-in cho tất cả accounts song song."""

    async def checkin_one(account: Account) -> dict[Game, CheckinResult]:
        try:
            return await run_checkin_for_account(session, account)
        except Exception:
            return {
                game: CheckinResult(
                    success=False,
                    status="failed",
                    day=None,
                    message=SYSTEM_MESSAGES["ERR_UNKNOWN_SECURE"],
                    error_kind="unknown",
                    outcome_unknown=True,
                )
                for game in Game
            }

    results = await asyncio.gather(*(checkin_one(account) for account in accounts))
    return {
        account.name: result for account, result in zip(accounts, results, strict=True)
    }


async def _fetch_cdkeys_with_fallback(
    session: HttpSession,
    accounts: list[Account],
) -> dict[Game, ProviderResult[list[str]]]:
    """Fetch the shared code list once per game.

    The list is public and shared across accounts, so a successful
    fetch — empty or not — is the answer for that game and stops
    there (normally exactly one request per game). Another account
    is only tried when the fetch itself failed (dead cookie,
    transport/provider error), preserving other games either way.
    """

    async def fetch_game(game: Game) -> ProviderResult[list[str]]:
        result: ProviderResult[list[str]] = ProviderResult(
            [], error=SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"]
        )
        for account in accounts:
            try:
                result = await fetch_cdkeys(session, account, game)
            except Exception:
                result = ProviderResult(
                    [],
                    error=SYSTEM_MESSAGES["ERR_UNKNOWN_SECURE"],
                    error_kind="unknown",
                )
            if result.success:
                return result
        return result

    results = await asyncio.gather(*(fetch_game(game) for game in Game))
    return dict(zip(Game, results, strict=True))


async def fetch_account_uids(
    session: HttpSession,
    accounts: list[Account],
) -> tuple[AccountUids, list[str]]:
    """Fetch every account's game roles (one request per account).

    Returns the UIDs by account/game/region plus one error line per
    account whose fetch failed; successful accounts are kept either way.
    """

    async def fetch_one(
        account: Account,
    ) -> ProviderResult[dict[Game, dict[str, str]]]:
        try:
            return await fetch_all_uids(session, account)
        except Exception:
            return ProviderResult(
                {}, error=SYSTEM_MESSAGES["ERR_UNKNOWN_SECURE"], error_kind="unknown"
            )

    results = await asyncio.gather(*(fetch_one(account) for account in accounts))
    account_uids: AccountUids = {}
    errors = []
    for account, result in zip(accounts, results, strict=True):
        if result.success:
            account_uids[account.name] = result.data
        else:
            errors.append(f"UIDs / {account.name}: {result.error}")
    return account_uids, errors


async def fetch_redemption_data(
    session: HttpSession,
    accounts: list[Account],
) -> RedemptionData:
    """Fetch dữ liệu nền (CDKeys và UIDs) cho tất cả accounts."""
    if not accounts:
        return RedemptionData({game: [] for game in Game}, {})

    # CDKeys: per-game fallback; UID discovery remains account-wide.
    # UIDs: per-account → fetch song song
    # Hai nhóm chạy đồng thời để không mất parallelism.
    cdkeys, (account_uids, uid_errors) = await asyncio.gather(
        _fetch_cdkeys_with_fallback(session, accounts),
        fetch_account_uids(session, accounts),
    )

    errors = [
        f"CDKeys / {game.value.name}: {result.error}"
        for game, result in cdkeys.items()
        if not result.success
    ] + uid_errors
    return RedemptionData(
        {game: result.data for game, result in cdkeys.items() if result.success},
        account_uids,
        errors,
        batch_offline_at={
            game: result.offline_at for game, result in cdkeys.items() if result.success
        },
        skipped_inactive={
            game: result.skipped_inactive
            for game, result in cdkeys.items()
            if result.success
        },
    )


async def run_redeem_for_all(
    session: HttpSession,
    accounts: list[Account],
    cdkeys: dict[Game, list[str]],
    account_uids: AccountUids,
    known_outcomes: KnownOutcomesStore | None = None,
) -> RedemptionResults:
    """Thực thi redeem cho các accounts có UID."""
    eligible = [
        account
        for account in accounts
        if any(
            cdkeys.get(game) and account_uids.get(account.name, {}).get(game)
            for game in Game
        )
    ]

    if not eligible:
        return {}

    async def redeem_one(
        account: Account,
    ) -> dict[Game, dict[str, dict[str, RedeemResult]]]:
        # One account's unexpected crash must not lose the other
        # accounts' redeem results; its codes report outcome unknown.
        try:
            return await run_redeem_for_account(
                session,
                account,
                cdkeys,
                account_uids[account.name],
                known_outcomes=known_outcomes,
            )
        except Exception:
            return {
                game: {
                    region: {
                        code: RedeemResult(
                            success=False,
                            message=SYSTEM_MESSAGES["ERR_UNKNOWN_SECURE"],
                            error_kind="unknown",
                            outcome_unknown=True,
                        )
                        for code in cdkeys.get(game, [])
                    }
                    for region in account_uids[account.name].get(game, {})
                }
                for game in Game
                if cdkeys.get(game) and account_uids[account.name].get(game)
            }

    results = await asyncio.gather(*(redeem_one(account) for account in eligible))
    return {
        account.name: result for account, result in zip(eligible, results, strict=True)
    }


def _describe(result: CheckinResult | RedeemResult) -> str:
    retcode = result.get("retcode")
    message = result["message"]
    return f"[{retcode}] {message}" if retcode is not None else message


def _checkin_failures(checkin_results: CheckinResults) -> list[str]:
    return [
        f"{account} · {game.value.name} · {_describe(result)}"
        for account, games in checkin_results.items()
        for game, result in games.items()
        if not result["success"] and result.get("status") != "no_character"
    ]


def _redeem_failures(redeem_results: RedemptionResults) -> list[str]:
    """Fatal redeem failures only — these decide the run's exit code.

    Known stable rejections (``-2017`` already used, ``-2011`` rank
    requirement) are *not* failures: the provider has given a definite
    answer for that account/game/region, and re-running changes nothing.
    They stay visible in the job summary and the run
    result JSON, and skipped ones are counted there — they just do not
    turn the run red. Everything else is fatal: unconfirmed outcomes,
    transport/schema errors, dead credentials (``-100``), other provider
    rejections (e.g. ``-2016``, ``-2001``, ``-2003``), and provider
    rejections with no retcode at all (unclassifiable, fail closed).
    """
    failures = []
    for account, game, region, code, result in iter_redeem_results(redeem_results):
        if (
            result["success"]
            or result.get("skipped_known_failure")
            or result.get("skipped_already_redeemed")
        ):
            continue
        if result.get("retcode") in KNOWN_NON_FATAL_REDEEM_RETCODES:
            continue
        failures.append(
            f"{account} · {game.value.name} · {region} · "
            f"{mask_sensitive(code)} · "
            f"{redact_sensitive(_describe(result), [code])}"
        )
    return failures


def parse_cli_args(argv: list[str] | None = None) -> argparse.Namespace:
    """CLI flags. ``argv=None`` parses ``sys.argv[1:]`` (entry point
    only); tests call :func:`main` without args and get the defaults."""
    parser = argparse.ArgumentParser(
        description="HoYoLab daily check-in & redeem codes"
    )
    parser.add_argument(
        "--accounts-from",
        default=None,
        metavar="SPEC",
        help="Account source: env (default), dotenv or dotenv:/path/to/.env; "
        "overrides ACCOUNTS_SOURCE",
    )
    parser.add_argument(
        "--mode",
        choices=list(RUN_MODES),
        default="full",
        help="full (default): check-in + redeem; redeem-only: validate "
        "cookies, fetch codes/UIDs and redeem new codes without check-in; "
        "checkin-only: validate cookies and check in only, without "
        "fetching codes or redeeming (roles are still read so the "
        "summary can name the servers each check-in covers)",
    )
    return parser.parse_args(argv)


def _run_context() -> tuple[int | None, str, str | None]:
    """CI metadata for the result file; None/local values when run locally."""
    run_id_raw = os.environ.get("GITHUB_RUN_ID")
    return (
        int(run_id_raw) if run_id_raw and run_id_raw.isdigit() else None,
        os.environ.get("GITHUB_EVENT_NAME") or "local",
        (os.environ.get("GITHUB_SHA") or "")[:7] or None,
    )


def _write_early_run_result(
    started_at: datetime,
    accounts: list[Account],
    failures: list[str],
    *,
    validation_masks: dict[str, str | None] | None = None,
    valid_names: set[str] | None = None,
    mode: RunMode = "full",
) -> None:
    """Best-effort result file (and job summary) for a run that exits
    before the main flow finishes.

    Early exits — no accounts, no parseable cookie, validation failed
    for every account, bad account source — still get a
    ``results/*.json`` with the right ``exit_code``, so the CI artifact
    is never silently empty. Writing never changes the exit code.
    """
    finished_at = datetime.now(UTC)
    run_id, trigger, commit = _run_context()
    masks = validation_masks or {}
    names = valid_names or set()
    write_run_result(
        build_run_result(
            run_id=run_id,
            trigger=trigger,
            commit=commit,
            trace_id=execution_context.trace_id,
            started_at=started_at,
            finished_at=finished_at,
            accounts=[
                {
                    "name": account.name,
                    "valid": account.name in names,
                    "email_mask": masks.get(account.name),
                }
                for account in accounts
            ],
            checkin_results={},
            redeem_results={},
            account_uids={},
            failures=list(failures),
            exit_code=1,
            mode=mode,
        )
    )
    write_job_summary({}, failures, execution_context.elapsed_seconds, mode=mode)


async def main(cli_args: argparse.Namespace | None = None) -> None:
    """Main flow.

    ``--mode redeem-only`` skips check-in entirely; ``--mode
    checkin-only`` validates cookies and checks in — it never fetches
    codes, never redeems and never touches the remembered
    redeem-outcome state. It still reads each account's game roles
    (one request per account, display-only: a failed read just leaves
    the servers off that account's summary cells) so the summary can
    name the servers each check-in covers.
    """
    mode: RunMode = (
        getattr(cli_args, "mode", "full") if cli_args is not None else "full"
    )
    started_at = datetime.now(UTC)
    execution_context.reset_timer()

    # Bước 1: Đọc accounts (env mặc định; --accounts-from / ACCOUNTS_SOURCE đổi nguồn)
    try:
        env_accounts = load_accounts(
            cli_args.accounts_from if cli_args is not None else None
        )
    except ValueError as error:
        # Bad source spec (e.g. ACCOUNTS_SOURCE=bogus): a clear error,
        # not a bare traceback — and still a result file for the run.
        message = f"Nguồn account không hợp lệ: {error}"
        log_error("SYSTEM", message)
        _write_early_run_result(started_at, [], [message], mode=mode)
        sys.exit(1)
    if not env_accounts:
        log_error("SYSTEM", SYSTEM_MESSAGES["VALIDATION_NONE_FOUND"])
        _write_early_run_result(
            started_at, [], [SYSTEM_MESSAGES["VALIDATION_NONE_FOUND"]], mode=mode
        )
        sys.exit(1)

    accounts: list[Account] = []
    failures: list[str] = []
    for name, cookie_str in sorted(
        env_accounts.items(), key=lambda item: account_sort_key(item[0])
    ):
        try:
            accounts.append(Account.from_cookie_string(name, cookie_str))
        except ValueError as error:
            failures.append(f"{name} · {error}")

    if not accounts:
        log_error("SYSTEM", SYSTEM_MESSAGES["VALIDATION_NONE_VALID"])
        _write_early_run_result(started_at, [], failures, mode=mode)
        sys.exit(1)

    # checkin-only never redeems, so it must not load/save (or prune)
    # the remembered redeem-outcome state either.
    known_outcomes: KnownOutcomesStore | None = None
    if mode != "checkin-only":
        known_outcomes = KnownOutcomesStore()
        known_outcomes.load()
    checkin_results: CheckinResults = {}
    redeem_results: RedemptionResults = {}
    cdkeys: dict[Game, list[str]] = {game: [] for game in Game}
    batch_offline_at: dict[Game, int | None] = {}
    skipped_inactive: dict[Game, int] = {}
    account_uids: AccountUids = {}
    validation_masks: dict[str, str | None] = {}
    valid_names: set[str] = set()

    async with create_session() as session:
        # Bước 2: Validate cookies
        validation = await validate_accounts(session, accounts, load_account_metadata())
        valid_accounts = validation.valid_accounts
        validation_masks = validation.email_masks
        valid_names = {account.name for account in valid_accounts}
        failures += validation.errors
        if not valid_accounts:
            log_error("SYSTEM", SYSTEM_MESSAGES["VALIDATION_ALL_FAILED"])
            _write_early_run_result(
                started_at,
                accounts,
                failures,
                validation_masks=validation.email_masks,
                valid_names=set(),
                mode=mode,
            )
            sys.exit(1)

        if mode == "checkin-only":
            # Validate + check-in, no code fetch, no redeem. Roles are
            # read alongside purely so the summary/result can name the
            # servers each check-in covers; a failed read is not a run
            # failure and never blocks the check-in itself.
            checkin_results, (account_uids, _uid_errors) = await asyncio.gather(
                run_checkin(session, valid_accounts),
                fetch_account_uids(session, valid_accounts),
            )
            failures += _checkin_failures(checkin_results)
        else:
            if mode == "redeem-only":
                # Evening run: no check-in, only fetch + redeem new codes.
                redemption_data = await fetch_redemption_data(session, valid_accounts)
            else:
                # Check-in + Fetch data song song
                checkin_results, redemption_data = await asyncio.gather(
                    run_checkin(session, valid_accounts),
                    fetch_redemption_data(session, valid_accounts),
                )
                failures += _checkin_failures(checkin_results)

            # Bước 4: Redeem (dựa trên dữ liệu đã fetch)
            cdkeys = redemption_data.cdkeys
            batch_offline_at = redemption_data.batch_offline_at
            skipped_inactive = redemption_data.skipped_inactive
            account_uids = redemption_data.account_uids
            failures += redemption_data.errors

            if any(cdkeys.values()):
                redeem_results = await run_redeem_for_all(
                    session,
                    valid_accounts,
                    cdkeys,
                    account_uids,
                    known_outcomes=known_outcomes,
                )
                if redeem_results:
                    failures += _redeem_failures(redeem_results)

    # Session đã đóng: ghi lại lỗi đã-biết rồi mới kết luận exit code.
    # Lưu state không bao giờ được đổi exit code (save() nuốt lỗi I/O).
    # checkin-only has no store: redeem state stays untouched.
    if known_outcomes is not None:
        known_outcomes.record_from_results(redeem_results)
        if any(cdkeys.values()):
            # Only prune when the fetch actually returned code data. An
            # all-failed (or empty) fetch must not count its codes as
            # "absent" — prune() itself also ignores games with no data.
            known_outcomes.prune({game: set(codes) for game, codes in cdkeys.items()})
        known_outcomes.save()

    exit_code = 1 if failures else 0
    finished_at = datetime.now(UTC)
    run_id, trigger, commit = _run_context()
    result_data = build_run_result(
        run_id=run_id,
        trigger=trigger,
        commit=commit,
        trace_id=execution_context.trace_id,
        started_at=started_at,
        finished_at=finished_at,
        accounts=[
            {
                "name": account.name,
                "valid": account.name in valid_names,
                "email_mask": validation_masks.get(account.name),
            }
            for account in accounts
        ],
        checkin_results=checkin_results,
        redeem_results=redeem_results,
        account_uids=account_uids,
        failures=failures,
        exit_code=exit_code,
        mode=mode,
        batch_offline_at=batch_offline_at,
        skipped_inactive=skipped_inactive,
    )
    # Ghi file kết quả không được đổi exit code (write_run_result nuốt lỗi I/O).
    write_run_result(result_data)

    write_job_summary(
        checkin_results,
        failures,
        execution_context.elapsed_seconds,
        redeem_results,
        mode=mode,
        batch_offline_at=batch_offline_at,
        skipped_inactive=skipped_inactive,
        account_uids=account_uids,
    )
    if exit_code:
        sys.exit(1)


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(main(parse_cli_args()))
