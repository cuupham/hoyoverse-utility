# HoYoLab Auto Check-in & Redeem Code Tool

> **Mục tiêu:** Tự động điểm danh hàng ngày và nhập redeem code cho 3 game Hoyoverse: **Genshin Impact**, **Honkai: Star Rail**, **ZZZ** thông qua GitHub Actions.

---


## 📚 Tài liệu kỹ thuật chi tiết

Dự án đã được phân tách thành các tài liệu nhỏ để dễ tra cứu và bảo trì:
- 📖 [API Contract & Configuration](api_contract.md) - Chi tiết các endpoints, headers, payloads cho Check-in/Redeem.
- 🏗️ [System Architecture & Flows](architecture.md) - Sơ đồ luồng, chiến lược asyncio, và cấu trúc thư mục.
- ⚠️ [Error Handling & Codes](error_codes.md) - Output console format, bảng mã lỗi và pattern xử lý ngoại lệ.

## 1. Tổng quan hệ thống

### 1.1. Games được hỗ trợ

| Game              | Code  |
|-------------------|-------|
| Genshin Impact    | `gs`  |
| Honkai: Star Rail | `sr`  |
| Zenless Zone Zero | `zzz` |

> [!NOTE]
> Chi tiết đầy đủ về Game ID, Act ID, Game Biz xem tại `src/games.json` (single source of truth, load qua `load_game_registry()` trong `src/models/game.py`). Thêm game mới = thêm 1 entry vào `src/games.json` + 1 dòng member trong enum `Game`; xem README, mục "Adding a game".

### 1.2. Servers/Regions

| Region | Code |
|--------|------|
| Asia   | `asia` |
| USA    | `usa` |
| Europe | `euro` |
| TW/HK  | `tw` |

> [!NOTE]
> Chi tiết region codes theo từng game xem tại `src/games.json` (dictionary `regions` của từng game); `REGIONS` và các reverse lookup trong `src/models/game.py` đều suy ra từ file này.

### 1.3. Quy tắc nghiệp vụ

- **Điểm danh (Check-in):** Không phân biệt server, chỉ cần account có chơi game đó
- **Nhập redeem code:** Phân biệt theo game + server (cần UID tương ứng)
- **Số lượng code mỗi live stream:** lấy động từ guide/material, không giả định số lượng hay hạn dùng cố định; code OFF/quá `offline_at` bị bỏ qua và đếm riêng.
- **Rate limit:** Delay giữa mỗi lần nhập code theo `REDEEM_DELAY_SECONDS` trong `src/config.py` (cooldown provider + margin).
- **Fetch result:** Kết quả rỗng thành công phải khác lỗi provider/transport/schema.
  Danh sách code dùng chung cho mọi account: fetch thành công (rỗng hay có code)
  là dừng cho game đó (thường đúng 1 request/game); chỉ fallback tuần tự sang
  account khác khi fetch lỗi.
- **Run status:** Lỗi fetch không được khôi phục hoặc có code nhưng không có UID
  sẽ được báo rõ và kết thúc với exit code 1. Account validation failures,
  check-in failures/challenges and redemption transport/schema errors also fail the run
  after independent work finishes. Known no-character and provider redemption
  rejections remain separate; see [error policy](error_codes.md).

---

## 2. Cấu hình GitHub Actions

### 2.1. Secrets

Mỗi account Hoyoverse được lưu dưới dạng cookie string trong GitHub Secrets:

```yaml
secrets:
  ACC_1: "<cookie_string_1>"
  ACC_2: "<cookie_string_2>"
  ACC_3: "<cookie_string_3>"
  ACC_4: "<cookie_string_4>"
  ACC_5: "<cookie_string_5>"
```

### 2.2. Workflow environment variables

The [daily workflow](../.github/workflows/daily-check-in.yml) exposes ACC_1 through ACC_5 only to the CLI step. Store these as secrets in the `live` environment and restrict that environment to the default branch. Add a workflow mapping explicitly if more accounts are required in Actions. Local runs discover all nonempty ACC_* values.

### 2.3. Cookie Format

```
mi18nLang=en-us; _HYVUUID=xxx; _MHYUUID=xxx; cookie_token_v2=xxx; account_mid_v2=xxx; account_id_v2=xxx; ltoken_v2=xxx; ltmid_v2=xxx; ltuid_v2=xxx; ...
```

**Các giá trị quan trọng cần trích xuất từ cookie:**
- `_MHYUUID` → Dùng cho header `x-rpc-device_id`
- `_HYVUUID` → Dùng cho một số API sign

### 2.4. Account model

[Account](../src/models/account.py) keeps only a read-only parsed cookie mapping (the raw copied header is not retained) and derives the whitelisted request header from it. Account.from_cookie_string parses supplied text; it does not read environment variables. Blank credentials and duplicate keys are rejected. Frozen attributes plus MappingProxyType keep the snapshot immutable; the per-account cookie jar is the one deliberately mutable part. Credentials are excluded from repr. This does not make Account a supported dictionary key. Each account also owns an in-memory cookie jar ([src/cookie_jar.py](../src/cookie_jar.py)): `Set-Cookie` values the server returns during a run (time-relative, e.g. WAF `acw_tc`/`cdn_sec_tc` with `Max-Age=3600`, session `SERVERID`/`SERVERCORSID`) are absorbed with their relative lifetime computed from receipt, scoped by Domain/Path, and overlaid on the secret cookie for later requests to the same host — including a server-side auth rotation mid-run. Jars are per-account, never shared across concurrent accounts, and never written back to the secret. Outgoing headers carry only the eight whitelisted snapshot cookies (`ltoken_v2`, `ltmid_v2`, `ltuid_v2`, `cookie_token_v2`, `account_mid_v2`, `account_id_v2`, `_MHYUUID`, `_HYVUUID`, canonical order); the rest of the copied header — including the timestamp-bound `DEVICEFP` trio, whose seed time cannot be refreshed by editing the number — never leaves the secret store.

## 3. GitHub Actions

[The workflow manifest](../.github/workflows/daily-check-in.yml) owns pinned actions, secret allowlist, concurrency, Python version and execution command. It has no `schedule` trigger; an external scheduler calls `workflow_dispatch` at 04:45 UTC+7 (`mode=full`), may dispatch `mode=redeem-only` (no check-in) around a new-version livestream, and may dispatch `mode=checkin-only` (validate cookies + check-in only; no code fetch, no redeem, remembered redeem-outcome state untouched; roles are read display-only so the summary can name the servers each check-in covers). The run result JSON records the mode in `run.mode`; a `checkin-only` run has an empty `redeem` list and zero redeem summary counts. [The CI workflow](../.github/workflows/ci.yml) owns the Python 3.11/3.13 verification matrix. No copied YAML implementation is maintained here.

## 4. Lưu ý quan trọng

> [!IMPORTANT]
> - Cookies có thể hết hạn sau một thời gian, cần update lại trong GitHub Secrets
> - Delay giữa các lần nhập code (`REDEEM_DELAY_SECONDS`, `src/config.py`) là BẮT BUỘC để tránh bị rate limit
> - API có thể thay đổi bất cứ lúc nào từ phía Hoyoverse

> [!WARNING]
> - KHÔNG commit cookies lên git repository
> - KHÔNG share cookies với người khác
> - Tool này chỉ dành cho mục đích cá nhân


---

## 5. Testing

Unit and integration tests use `pytest` kết hợp với `pytest-asyncio` và mock
responses. Live API health checks are separate and read-only; they validate read responses and do not exercise write endpoints.

### 5.1. Cấu trúc Testing

Test ownership follows the current paths under `tests/unit/`,
`tests/integration/`, and `tests/api_health/`; local cookie setup is under
`tests/auth/`. The `[tool.pytest.ini_options]` section of `pyproject.toml` is the source of truth for test
discovery and markers.

### 5.2. Các kịch bản Test quan trọng

- **Session Isolation**: transport production tạo session mới cho từng request và cookie jar riêng theo account; fallback aiohttp dùng `DummyCookieJar`. Cookie không rò giữa các tài khoản chạy song song.
- **Header Differentiation**: Kiểm tra `x-rpc-*` headers được gửi đúng theo từng loại game (Sol vs Luna).
- **Redeem independence**: Mỗi code và region được thử độc lập; không suy diễn
  Hyl retcode thành expiry hoặc region ineligibility và không suppress code
  khác sau một lỗi.
- **Account Validation**: Đảm bảo cookie được parse chính xác và ném lỗi nếu thiếu các key bắt buộc (`_MHYUUID`, `_HYVUUID`, `cookie_token_v2`, `account_id_v2`).
- **Display Formatting**: Nhãn check-in và dòng kết quả cho job summary format đúng theo status, không suy từ message của provider.
- **Fetch UIDs**: Đảm bảo fetch UIDs trong 1 request (map ngược game_biz/region về model) và lọc đúng accounts có UID.
- **Typed fetch and fallback**: Kiểm tra `ProviderResult`/`RedemptionData`, fallback
  per-game theo account, và lỗi chưa khôi phục được hiển thị rõ.
- **Main Flow**: Test orchestration flow end-to-end (validate → check-in → fetch → redeem).

### 5.3. Cách chạy Test

Commands live in the [README](../README.md#local-development) and [tests/README.md](../tests/README.md); CI is defined by `.github/workflows/ci.yml`, which owns the checks, Python versions, coverage gate and path filters.

---

## 6. Roadmap & Tương lai (Planned)

### 🧹 Clean Logistics Report
Cải thiện hiển thị: Tự động ẩn danh sách các account có UID fetch thành công
nhưng mapping rỗng trong phần Redeem Code để báo cáo gọn gàng, chuyên nghiệp hơn.
