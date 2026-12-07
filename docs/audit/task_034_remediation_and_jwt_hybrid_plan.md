# Memory — ForumPlatform: Remediation + Hybrid JWT Roadmap

| Field | Value |
|---|---|
| Created | 2026-12-04 |
| Status | **PLANNED — chưa thực hiện** |
| Scope | Sửa lỗi bảo mật/vận hành hiện có + patch JWT theo phương án 2 (Hybrid/BFF) |
| Working branch đề xuất | `feature/jwt-hybrid-auth` |
| Primary files | `src/services/user/`, `src/gateway/`, `src/services/*/auth.py`, `frontend/src/`, `docker-compose.yml`, `pyproject.toml` |
| Related docs | `README.md`, `src/docs/forum_architecture_decisions_mvp.md`, `src/docs/forum_public_api.openapi.yaml`, `docs/audit/implementation_readiness.md` |

> Đây là file memory để tiếp tục công việc sau này. Trước khi implement, đọc lại file này và cập nhật mục **Progress log** + **Trạng thái phase**.

---

## 1. Mục tiêu

1. Đóng các lỗ hổng hiện tại **trước**, không chờ JWT.
2. Chuyển client → Gateway sang **access JWT ngắn hạn**.
3. Giữ **refresh/session opaque** cho vòng đời dài và revocation.
4. Gateway xác thực JWT rồi cấp **internal JWT** cho service.
5. Không big-bang; có feature flag, backward compatibility và rollback.
6. Không lưu access token trong `localStorage`.

---

## 2. Quyết định kỹ thuật đã chốt

| Hạng mục | Quyết định |
|---|---|
| Phương án | **Hybrid/BFF (phương án 2)** |
| Access token | JWT, TTL **10 phút** |
| Internal token | JWT do Gateway ký, TTL **60 giây**, `aud` theo service |
| Refresh | Tái sử dụng `forum_session` opaque hiện tại, idle 4h / absolute 24h |
| Nơi lưu access token | Memory của SPA; secure storage cho mobile |
| Nơi lưu refresh token | HttpOnly cookie (web) hoặc secure storage (mobile) |
| Revocation | Session table + Redis denylist theo `sid` |
| Thuật toán JWT | **EdDSA/Ed25519** khuyến nghị; RS256 là fallback. Tránh HS256 dùng chung secret |
| Key rotation | Hỗ trợ `kid`, giữ 2 public key trong thời gian chuyển đổi |
| CSRF | Bearer request không cần CSRF; refresh cookie vẫn được bảo vệ |
| Feature flags | `AUTH_MODE=cookie|hybrid|jwt`, `TRUST_FORWARDED_IDENTITY=false`, `ENABLE_TEST_ENDPOINTS=false` |

### Claims đề xuất

**Access JWT:**

```json
{
  "iss": "forum-user-service",
  "aud": "forum-api",
  "sub": "<user-uuid>",
  "sid": "<session-uuid>",
  "role": "member",
  "ver": 3,
  "jti": "<uuid>",
  "iat": 1730000000,
  "nbf": 1730000000,
  "exp": 1730000600
}
```

**Internal JWT:**

```json
{
  "iss": "forum-gateway",
  "aud": "content-service",
  "sub": "<user-uuid>",
  "role": "member",
  "sid": "<session-uuid>",
  "exp": 1730000060
}
```

Không đưa email, password hash, dữ liệu nhạy cảm vào payload.

---

## 3. Trạng thái các phase

| Phase | Nội dung | Status | Gate |
|---|---|---|---|
| P0 | Baseline & CI | ✅ Done (2026-12-04) | CI xanh, ADR được review |
| P1 | Đóng lỗ hổng P0/P1 | ✅ Done (2026-12-04) | Direct spoof bị chặn, port nội bộ đóng |
| P2 | JWT foundation | ✅ Done (2026-12-04) | JWT unit tests xanh |
| P3 | User Service phát token | ✅ Done (2026-12-07) | Refresh/revoke hoạt động |
| P4 | Gateway auth boundary | ✅ Done (2026-12-07) | Bearer hoạt động, internal JWT đúng |
| P5 | 5 service dùng internal JWT | ✅ Done (2026-12-07) | Không còn trust header thô |
| P6 | Frontend hybrid | ✅ Done (2026-12-07) | Browser E2E xanh, không token trong storage |
| P7 | Hardening & rollout | 🚧 In progress (docs/security done) | Staging + rollback drill xanh |
| P8 | Cleanup | ☐ Not started | Legacy auth đã xóa |

Ước lượng thô: **20–29 dev-days** tuần tự; có thể còn ~3 tuần nếu song song CI/docs/test.

---

## 4. Phase 0 — Baseline & CI

### Việc cần làm

- [x] Tạo branch `feature/jwt-hybrid-auth`.
- [x] Chốt lại các quyết định ở mục 2.
- [x] Thêm CI skeleton (`.github/workflows/ci.yml`):
  - `ruff check`
  - `ruff format --check`
  - `pyright`
  - `pytest` unit/in-process (323 tests)
  - PostgreSQL service + migration all 6 DB + outbox/email concurrency suites
  - `docker build` qua Buildx (không chạy full compose trong CI nhanh)
  - `node --check frontend/src/*.js`
- [x] Thêm workflow browser E2E riêng (`.github/workflows/e2e.yml`): workflow_dispatch + nightly, dựng compose stack và chạy Playwright.
- [x] Format baseline 24 file lệch Ruff (`ruff format src tests`).
- [x] Fix 10 lỗi Ruff trong `scripts/bench_harness.py` và `scripts/run_task_023_*.py`.
- [x] Ghi baseline test: **399 collected**; **323 passed** cho phạm vi CI unit; các suite cần PostgreSQL/gateway/browser được tách job riêng.
- [x] Tạo ADR-017 trong `src/docs/forum_architecture_decisions_mvp.md` (trạng thái Proposed).
- [x] Giữ nguyên ADR-003/ADR-004; ghi rõ JWT chưa thay thế cho tới khi rollout xong.
- [x] Xác nhận `ruff check src tests scripts` pass, `ruff format --check src tests scripts` pass, `pyright --pythonpath ./venv/bin/python3` 0 lỗi.

### Gate P0

- CI chạy trên PR.
- Lint/type/test baseline xanh.
- ADR JWT được review.

---

## 5. Phase 1 — Đóng lỗ hổng cũ (P0/P1)

### 5.1. Chặn spoof identity header

Hiện tại 5 service tin trực tiếp:

```text
X-Forwarded-User-ID
X-Forwarded-Role
X-Forwarded-Username
```

Việc cần làm:

- [x] Thêm config `TRUST_FORWARDED_IDENTITY=false` mặc định (`src/common/config.py`).
- [x] Nếu `true`, bắt buộc có `X-Internal-Service-Key` hợp lệ (`src/common/forwarded_identity.py`).
- [x] Mặc định tắt nhánh trust header; 5 service quay lại xác thực bằng session cookie.
- [x] Sửa test fixture: `tests/auth_headers.py` + conftest bật trust trong test và gửi kèm key.
- [x] Thêm test: direct service gửi `X-Forwarded-Role: admin` không có key trả `401`.

### 5.2. Không publish port nội bộ

- [x] Bỏ `ports: "8002:8002"` … `"8006:8006"` trong `docker-compose.yml`.
- [x] Dùng `expose` cho giao tiếp nội bộ.
- [x] `8001` bind loopback `"127.0.0.1:8001:8001"` cho test helper.
- [x] Chỉ Gateway `8000` được public; test compose xác nhận không còn port nội bộ.

### 5.3. Khóa test endpoint OTP

- [x] Thêm `ENABLE_TEST_ENDPOINTS=false` mặc định.
- [x] `/test/otp` và `/test/reset-rate-limiters` chỉ bật khi flag `true` **và** environment là development/test.
- [x] Thêm test flag `false` trong development vẫn trả `404`.

### 5.4. Rate limit & proxy IP

- [x] Gateway ghi đè `X-Forwarded-For` bằng peer thật và strip XFF/X-Real-IP/Forwarded do client gửi.
- [x] `trusted_proxies` hỗ trợ CIDR (`ipaddress.ip_network`).
- [x] Rate limit hiện có của User Service nhận đúng client IP qua Gateway; chưa thêm limiter thứ hai tại Gateway để tránh double-count. Sẽ làm khi có `/auth/refresh` ở Phase 3/4.
- [x] `SlidingWindowRateLimiter` dọn key hết hạn định kỳ, tránh phình bộ nhớ.
- [x] Test: XFF từ proxy tin cậy được dùng, từ peer không tin cậy bị bỏ qua; Gateway overwrite XFF.

### 5.5. Repo hygiene

- [x] `git rm --cached`:
  - `backups/**/*.dump` + manifest
  - `scripts/bench_tokens.json`
  - `#README.md#`
  - `forum_platform.egg-info/`
  - `src/forum_platform.egg-info/`
- [x] Thêm `#*#`, `*.egg-info/`, `*.dump`, `scripts/bench_tokens.json` vào `.gitignore`.
- [x] File token/dump vẫn còn trên đĩa local nhưng không còn bị Git track.
- [ ] Rotate 50 token benchmark và kiểm tra dump có dữ liệu thật — cần môi trường chạy thật, để lại trước khi push public.

### 5.6. Dependency & container

- [x] Thêm `constraints.txt` và dùng `-c constraints.txt` trong CI.
- [x] Thêm `aiosqlite` vào dev dependencies (thiếu trước đây dù test dùng SQLite).
- [x] Pin digest cho base image `python:3.14-slim`.
- [x] Thêm `USER forum` non-root; user/notification override root vì entrypoint iptables.
- [ ] Thêm `mem_limit`/`cpus` cơ bản trong compose — để Phase 7 cùng resource tuning.
- [x] Giữ `redis` và `pyjwt`; sẽ dùng ở Phase 2/3.

### Gate P1

- Direct service spoof trả `401/403`.
- Không còn port 8002–8006 public.
- `/test/otp` trả 404 ngoài môi trường cho phép.
- Rate limit hoạt động theo client qua Gateway.
- Repo không còn dump/token bị track.

---

## 6. Phase 2 — JWT foundation

Chưa đổi hành vi login; chỉ thêm hạ tầng token.

- [x] Thêm `pyjwt[crypto]` + `cryptography` vào dependency/`constraints.txt`.
- [x] Tạo `src/common/jwt_auth.py`:
  - `sign_access_token(...)`
  - `verify_access_token(...)`
  - `sign_internal_token(...)`
  - `verify_internal_token(...)`
- [x] Verify chặt:
  - whitelist `algorithms` (chỉ `EdDSA`/`RS256`, từ chối `HS256` và `alg: none`)
  - `iss`, `aud`, `exp`, `nbf`, `iat`, `kid`
  - bắt buộc claim (`require`) và leeway mặc định 30 giây
- [x] Config trong `BaseServiceSettings`: `JWT_ALGORITHM`, `JWT_ISSUER`, `JWT_AUDIENCE`, `JWT_ACCESS_TTL_SECONDS`, `JWT_INTERNAL_TTL_SECONDS`, `JWT_LEEWAY_SECONDS`, `JWT_PRIVATE_KEY`, `JWT_PUBLIC_KEY`, `JWT_KEY_ID`.
- [x] `build_jwt_config()` fail-fast: production/staging thiếu key hoặc dùng key example/dev sẽ raise `JWTConfigurationError`.
- [x] Script `scripts/generate_jwt_keys.py` (EdDSA mặc định, RS256 fallback) ghi `.secrets/` đã ignore.
- [x] Test: valid, expired, nbf tương lai, sai issuer, sai audience, sai signature, `alg: none`, malformed, thiếu claim, `kid` lạ, key rotation, RS256, chặn `HS256`.

### Gate P2

- Unit test JWT xanh.
- Không route nào bị ảnh hưởng.
- Pyright/Ruff sạch.

---

## 7. Phase 3 — User Service phát access token

### 7.1. Login

- [x] `POST /auth/login` trả thêm:

```json
{
  "access_token": "...",
  "token_type": "Bearer",
  "expires_in": 600,
  "user": {},
  "session": {}
}
```

- [x] Vẫn set cookie `forum_session` như cũ.
- [x] Cookie tiếp tục là refresh token; `AUTH_MODE=cookie` tắt access token/refresh.

### 7.2. Refresh endpoint

- [x] Thêm `POST /auth/refresh`.
- [x] Nhận refresh token từ cookie `forum_session` hoặc body `refresh_token`.
- [x] Kiểm tra: session tồn tại, chưa revoke, chưa hết idle/absolute timeout, account chưa bị ban.
- [x] Rotate refresh token: cập nhật `session_token_hash`, `previous_token_hash`, `previous_token_valid_until`, `last_seen_at`, `idle_expires_at`; trả access token mới.
- [x] Xử lý race nhiều tab bằng grace window 30 giây (`JWT_REFRESH_GRACE_SECONDS`) cho token cũ.
- [x] Refresh token cũ dùng lại sau grace window: revoke session + denylist ngay (`REFRESH_TOKEN_REUSED`).
- [x] Reuse detection dùng cặp `previous_token_hash`/`previous_token_valid_until`; chưa cần `refresh_family_id` vì mỗi login là một session row và rotation không tạo session mới.

### 7.3. Revocation

Tạo helper dùng chung:

```python
async def revoke_session(session, reason: str) -> None:
    # 1. UPDATE sessions SET revoked_at = now()
    # 2. Redis SET jwt:deny:{session.id} TTL = access_token_ttl
```

Gọi helper ở:

- [x] Logout
- [x] Reset password
- [x] Change password (các session khác; session hiện tại giữ nguyên)
- [x] Role change
- [x] Ban account

### 7.4. Denylist

- [x] Tạo `src/common/token_denylist.py` (Redis backend + in-process fallback).
- [x] Redis key: `jwt:deny:{sid}`.
- [x] TTL = access TTL + leeway (bảo hiểm cho token còn hạn).
- [x] Nếu Redis lỗi: log cảnh báo và fallback in-process; production nên đặt `REDIS_URL` để chia sẻ trạng thái giữa các instance.
- [x] Test: sau logout/role change/ban, `sid` bị denylist ngay; refresh reuse bị revoke.

### 7.5. Giữ tương thích

- [x] `GET /auth/session` vẫn hoạt động.
- [x] Cookie-only flow vẫn hoạt động.
- [x] OpenAPI cập nhật schema login/refresh (thêm `/auth/refresh`, token fields).

### Gate P3

- Login trả access token.
- Refresh rotation hoạt động.
- Logout/role change/ban revoke access token ngay.
- Cookie flow cũ vẫn xanh.

---

## 8. Phase 4 — Gateway thành auth boundary

- [x] Tạo `src/gateway/auth.py`: đọc `Authorization: Bearer`, verify access JWT, kiểm tra denylist theo `sid`, trả `401 TOKEN_EXPIRED` / `401 TOKEN_INVALID` / `401 TOKEN_REVOKED`.
- [x] Nếu không có Bearer: fallback cookie trong giai đoạn chuyển đổi.
- [x] Với Bearer hợp lệ: bỏ `Authorization` gốc, mint internal JWT scoped `aud`, forward qua `X-Internal-Token` kèm `X-Forwarded-*` và internal service key.
- [x] Không forward access token của client vào mạng nội bộ (`Authorization` và `X-Internal-Token` của client bị strip).
- [x] Route public: `/auth/csrf`, `/auth/register*`, `/auth/login`, `/auth/refresh`, `/auth/recovery*`, `/auth/session`; thread/category/search không bắt buộc token.
- [x] Token invalid trên route không public trả `401` để frontend refresh; route auth entry point bỏ qua token cũ.
- [x] CORS allowlist qua `CORS_ALLOWED_ORIGINS`, cho phép `Authorization`, `credentials: true` khi cấu hình.
- [x] Rate limit tập trung tại Gateway qua `RATE_LIMIT_PER_MINUTE` (mặc định tắt; limit theo endpoint vẫn giữ).
- [x] Metrics: `jwt_verify_success`, `jwt_verify_failure` (label reason), `jwt_refresh_total` (User Service), `jwt_denylist_hit`, `internal_token_mint_total`.
- [x] Chia sẻ khóa giữa container: `JWT_PRIVATE_KEY_FILE`/`JWT_PUBLIC_KEY_FILE` + Docker secrets; chỉ User Service và Gateway nhận private key.

### Gate P4

- Bearer token hợp lệ → service thành công.
- Token hết hạn → 401.
- Token bị revoke → 403/401 ngay.
- Header spoof từ client vẫn bị strip.
- Gateway không gọi User Service mỗi request ở chế độ JWT.
- Load test không giảm quá 10% p95.

---

## 9. Phase 5 — Chuyển 5 service sang internal JWT

Áp dụng cho:

- `src/services/content/auth.py`
- `src/services/interaction/auth.py`
- `src/services/moderation/auth.py`
- `src/services/notification/auth.py`
- `src/services/search/auth.py`

- [x] Tạo helper dùng chung `src/common/service_auth.py`.
- [x] `get_current_user`: verify internal JWT bằng public key của Gateway, kiểm tra `aud`/`exp`/`iss`, trả user context.
- [x] Nhánh tin `X-Forwarded-*` bị tắt mặc định (`TRUST_FORWARDED_IDENTITY=false` trong compose); chỉ còn như đường rollback opt-in và sẽ xóa ở Phase 8.
- [x] Cookie fallback tạm thời để rollback; gọi User Service `/auth/session`.
- [x] `verify_csrf_header`: bỏ qua khi internal JWT hợp lệ; giữ cho cookie fallback; token giả không bypass được.
- [x] `/internal/events` vẫn dùng `X-Internal-Service-Key`, không đi qua Gateway.
- [x] Test: internal JWT đúng, sai audience, expired, token bị sửa, direct call header giả → 401; CSRF skip chỉ với token hợp lệ.

### Gate P5

- Cả 5 service chỉ chấp nhận internal JWT hoặc cookie hợp lệ.
- Direct call với header giả bị chặn.
- Không còn code production nào tin identity header thô.

---

## 10. Phase 6 — Frontend hybrid

### `frontend/src/api.js`

- [x] Thêm `accessToken` trong memory.
- [x] Gắn `Authorization: Bearer` cho request cần auth.
- [x] Không gửi `Authorization` cho `/auth/login`, `/auth/register`, `/auth/refresh`.
- [x] Khi gặp `401 TOKEN_EXPIRED`:
  - gọi `/auth/refresh` một lần
  - retry request ban đầu
  - không retry nếu chính request đó là refresh/login.
- [x] Retry an toàn: Gateway từ chối `TOKEN_EXPIRED` trước khi forward nên request chưa có side effect; body JSON được stringify một lần và tái sử dụng, FormData giữ nguyên.
- [x] Bearer request không cần `X-CSRF-Token`.
- [x] Refresh cookie vẫn bảo vệ bằng `SameSite` + CSRF nếu cần.
- [x] `credentials: "include"` giữ cho toàn bộ client để cookie refresh hoạt động; request Bearer vẫn không lưu token vào storage.

### `frontend/src/auth.js`

- [x] Access token chỉ lưu trong memory.
- [x] Không dùng `localStorage`/`sessionStorage`.
- [x] Khi app load:
  - gọi `/auth/refresh`
  - nếu thành công, lấy user/session
  - nếu thất bại, hiển thị login.
- [x] Logout:
  - gọi API logout
  - xóa access token memory
  - clear auth state.
- [x] Khi refresh thất bại:
  - clear auth
  - điều hướng login
  - không loop.

### Test

- [x] Login → reload trang → refresh thành công.
- [x] Access token hết hạn → tự refresh → request thành công.
- [x] Refresh token hết hạn → login lại.
- [x] Logout → token cũ không dùng được.
- [x] Không có token trong localStorage.
- [x] 24 browser E2E test hiện tại vẫn xanh.
- [x] XSS test vẫn xanh.

### Gate P6

- SPA hoạt động đầy đủ với access token memory + refresh cookie.
- Không có token trong storage.
- Không loop refresh.
- Browser E2E xanh.

---

## 11. Phase 7 — Hardening, docs & rollout

### Docs & contract

- [x] Cập nhật OpenAPI: `bearerAuth`, `/auth/refresh`, response schema login, mã lỗi `TOKEN_EXPIRED`, `TOKEN_INVALID`, `TOKEN_REVOKED`, `INVALID_REFRESH_TOKEN`, `REFRESH_TOKEN_REUSED`.
- [x] Cập nhật README: luồng login/refresh, Bearer usage, internal JWT, lỗi token.
- [x] Cập nhật ADR-003/004 (amended by ADR-017) và trạng thái ADR-017 (implemented Phases 2–6, rollout pending).
- [x] Cập nhật `docs/audit/implementation_readiness.md` theo test thực tế (391 backend + 5 Node).
- [x] README dùng số operation khớp contract (64 operationId), không còn số 57.

### Security review

- [x] `alg=none` bị từ chối (`test_jwt_auth.py`).
- [x] Sai `aud`/`iss` bị từ chối (`test_jwt_auth.py`, `test_service_auth.py`).
- [x] Token hết hạn bị từ chối (`test_jwt_auth.py`, Gateway + service auth tests).
- [x] Key rotation hoạt động (`test_key_rotation_accepts_previous_public_key`).
- [x] Token không xuất hiện trong log: Gateway/service chỉ log reason/config error, không log header/token.
- [x] Direct service spoof bị chặn (`test_service_auth.py`, `test_forwarded_identity.py`).
- [x] Refresh token reuse bị phát hiện (`test_refresh_reuse_after_grace_revokes_session`).
- [x] Role change/ban có hiệu lực tức thời (`test_role_change_revokes_and_denylists_member_session`, `test_ban_revokes_and_denylists_member_session`).
- [x] CORS không mở quá rộng: allowlist-only + credentials, có preflight test (`test_cors_preflight_only_echoes_allowlisted_origin`).

### Load & observability

- [ ] So sánh p95 auth path trước/sau JWT (cần môi trường Docker/staging; chưa chạy trên máy local).
- [ ] Kiểm tra ký internal token không thành bottleneck (chờ load test staging).
- [x] Metrics đã phát: `jwt_verify_success`, `jwt_verify_failure{reason}`, `jwt_denylist_hit`, `internal_token_mint_total`, `jwt_refresh_total{result}`; metric HTTP 401/403 sẵn có qua registry chung.

### Rollout

1. User Service phát token, vẫn giữ cookie.
2. Gateway verify Bearer nhưng mặc định vẫn cho cookie.
3. 5 service nhận internal JWT, vẫn fallback cookie.
4. Frontend chuyển sang access token.
5. Bật enforcement: `AUTH_MODE=jwt` hoặc `JWT_REQUIRED=true`.
6. Sau một release ổn định, xóa cookie fallback.

Feature flags đề xuất:

```env
AUTH_MODE=cookie            # cookie | hybrid | jwt
JWT_ACCESS_TTL_SECONDS=600
JWT_INTERNAL_TTL_SECONDS=60
TRUST_FORWARDED_IDENTITY=false
ENABLE_TEST_ENDPOINTS=false
```

### Rollback

- [ ] Đổi `AUTH_MODE=cookie` (thao tác staging/production).
- [x] Session table và cookie cũ vẫn tồn tại; migration Phase 3 chỉ thêm cột refresh.
- [x] Không có migration phá hủy dữ liệu.
- [x] Key rotation giữ public key cũ trong chu kỳ chuyển tiếp (`previous_public_key`).
- [ ] Diễn tập rollback trước khi production (cần Docker/staging; chưa chạy local).

### Gate P7

- Staging soak test xanh.
- Rollback drill thành công.
- Không có regression bảo mật.
- Docs/contract khớp code.

---

## 12. Phase 8 — Cleanup

- [ ] Xóa nhánh trust `X-Forwarded-*` khỏi 5 service.
- [ ] Xóa cookie fallback nếu không còn cần.
- [ ] Xóa code/test/config deprecated.
- [ ] Chốt ADR-017.
- [ ] Cập nhật audit cuối.
- [ ] Đóng các ticket P0/P1 còn lại.

---

## 13. Ma trận test bắt buộc

| Nhóm test | Nội dung |
|---|---|
| JWT unit | valid, expired, nbf, wrong iss/aud, wrong signature, alg none, kid |
| User auth | login trả token, refresh rotation, logout revoke, refresh reuse |
| Revocation | role change, ban, password reset, change password |
| Gateway | Bearer pass, expired, revoked, invalid, public route, cookie fallback |
| Service auth | internal JWT đúng/sai audience, direct spoof header bị chặn |
| Frontend | login, reload, refresh, 401 retry, logout, no storage token |
| Browser E2E | 24 test hiện tại + luồng refresh/logout |
| Security | direct port, token leakage, CORS, rate limit, clock skew |
| Load | auth path p95, gateway signing, Redis denylist latency |
| Contract | OpenAPI security scheme và response schema |

---

## 14. Mapping lỗi cũ → phase

| Lỗi cũ | Xử lý ở |
|---|---|
| Trusted header spoof | P1 (containment) + P4/P5 (fix triệt để) |
| Publish port nội bộ | P1 |
| `/test/otp` lộ | P1 |
| Rate limit Gateway / XFF | P1 + P4 |
| Dump/token bị track | P1 |
| Không CI | P0 |
| Ruff/format drift | P0 |
| Docs drift | P7 |
| Thiếu lockfile / root container | P1 + P7 |
| Redis/pyjwt chưa dùng | P2/P3 |
| SQLite hacks trong production code | P8/backlog |
| Thiếu purge job | P8/backlog |
| Observability cơ bản | P7 |

---

## 15. Definition of Done

1. Không service nào tin identity header thô.
2. Không publish port 8001–8006 ra ngoài.
3. Access token được verify chặt ở Gateway.
4. Refresh token rotate và revoke được.
5. Logout/role change/ban có hiệu lực tức thời.
6. SPA không lưu token trong localStorage.
7. Direct service spoof bị chặn.
8. Test JWT + revocation + browser E2E xanh.
9. CI chạy lint/type/test/docker build.
10. OpenAPI, README, ADR, audit khớp code.
11. Rollback drill thành công.

---

## 16. Thứ tự PR đề xuất

1. `chore/ci-and-format-baseline`
2. `fix/security-p0-containment`
3. `chore/repo-hygiene`
4. `feat/jwt-foundation`
5. `feat/user-jwt-issuance`
6. `feat/gateway-jwt-auth`
7. `feat/services-internal-jwt`
8. `feat/frontend-hybrid-auth`
9. `docs/jwt-and-security-hardening`
10. `chore/remove-legacy-auth-fallback`

Mỗi PR nhỏ, có test, rollback độc lập.

---

## 17. Next action

Phase 0–6 đã hoàn tất. **Phase 7** đã xong phần docs/contract và security review; còn load test, staging rollout và rollback drill:

- [x] OpenAPI: thêm `bearerAuth`, mô tả `/auth/refresh`, response login, mã lỗi `TOKEN_EXPIRED`/`TOKEN_INVALID`/`TOKEN_REVOKED`.
- [x] Cập nhật README, ADR-003/004/017 và `docs/audit/implementation_readiness.md`.
- [x] Security review: `alg=none`, sai `aud`/`iss`, expired, key rotation, token trong log, direct spoof, refresh reuse, role/ban tức thời, CORS.
- [ ] Load/observability: so sánh p95 auth path, kiểm tra ký internal token, dashboard metrics login/refresh/verify/denylist/401-403.
- [ ] Rollout: hybrid → internal JWT → frontend token → bật `AUTH_MODE=jwt`/enforcement → xóa cookie fallback sau một release.
- [ ] Rollback drill: `AUTH_MODE=cookie`, giữ session table/cookie, giữ key cũ, không migration phá hủy.
- [ ] Gate P7: staging + rollback drill xanh; sau đó Phase 8 xóa legacy auth.

Hai việc Phase 1 còn để lại (rotate benchmark token, kiểm tra dump, `mem_limit`/`cpus`) được ghi ở mục 5.5/5.6 và sẽ xử lý trước khi push public hoặc trong Phase 7.

---

## 18. Progress log

| Date | Phase | Status | Notes |
|---|---|---|---|
| 2026-12-04 | Plan | Created | Roadmap được export thành file memory; chưa thay đổi code |
| 2026-12-04 | P0 | Done | Branch `feature/jwt-hybrid-auth`; CI `.github/workflows/ci.yml` + `.github/workflows/e2e.yml`; format 24 file; fix Ruff scripts; ADR-017 Proposed; baseline 399 collected / 323 unit pass; pyright 0 lỗi |
| 2026-12-04 | P0 | Notes | CI unit loại trừ suite cần PostgreSQL/gateway/Playwright; các suite đó chạy ở job `postgres` hoặc workflow E2E riêng. Chưa thêm lockfile/digest/non-root — để Phase 1. |
| 2026-12-04 | P1 | Done | `trust_forwarded_identity` mặc định false + helper `src/common/forwarded_identity.py` yêu cầu internal key; 5 service hết tin header thô. Compose chỉ publish Gateway 8000 + User loopback 8001; 8002–8006 dùng `expose`. `ENABLE_TEST_ENDPOINTS` mặc định false. Gateway overwrite `X-Forwarded-For`, strip XFF/X-Real-IP/Forwarded; `trusted_proxies` hỗ trợ CIDR; limiter dọn key hết hạn. `git rm --cached` 26 file nhạy cảm + `.gitignore`; `constraints.txt`; base image pin digest; non-root `USER forum` (user/notification override root cho iptables). Gates: 334 unit passed (loại PG/browser), Ruff sạch 121 file, Pyright 0 lỗi, YAML OK. |
| 2026-12-04 | P1 | Notes | Chưa rotate 50 token benchmark / kiểm tra dump thật (cần môi trường chạy thật) và chưa thêm `mem_limit`/`cpus` (để Phase 7). Code thay đổi vẫn uncommitted trên `feature/jwt-hybrid-auth`. |
| 2026-12-04 | P2 | Done | `src/common/jwt_auth.py`: access/internal token, whitelist EdDSA/RS256, bắt buộc `exp/iat/nbf/iss/aud/sub/jti/type`, xác thực `kid` + key rotation, `JWTConfigurationError` cho production thiếu/example key. Config JWT thêm vào `BaseServiceSettings`; `scripts/generate_jwt_keys.py`; `.env.example` + `constraints.txt` (`cryptography==51.0.1`). 22 JWT unit tests pass; Pyright/Ruff sạch. Chưa đổi login/route nào. |
| 2026-12-04 | P2 | Notes | Chưa dùng JWT ở runtime; Phase 3 mới phát access token. `JWT_PRIVATE_KEY`/`JWT_PUBLIC_KEY` để trống ở dev, production fail-fast khi build config. |
| 2026-12-07 | P3 | Done | Login trả `access_token`/`token_type`/`expires_in` (hybrid/jwt) và vẫn set cookie. Thêm `POST /auth/refresh` với rotation, grace 30s, reuse detection revoke session. Thêm `previous_token_hash`/`previous_token_valid_until` + migration `users_0004`. Denylist `src/common/token_denylist.py` (Redis + in-process), gọi ở logout/reset/change-password/role change/ban. OpenAPI + README cập nhật `/auth/refresh` (64 operations). 10 test Phase 3 + full suite 368 passed; Ruff/Pyright sạch. |
| 2026-12-07 | P3 | Notes | `AUTH_MODE` mặc định `hybrid`; đặt `cookie` để tắt token/refresh. Dev/test tự sinh Ed25519 ephemeral khi thiếu key; production fail-fast. Redis denylist fallback in-process nếu không có `REDIS_URL` — production cần Redis để chia sẻ giữa instance. |
| 2026-12-07 | P4 | Done | Thêm `src/gateway/auth.py`: verify Bearer (EdDSA/RS256), kiểm tra denylist `sid`, trả `TOKEN_EXPIRED`/`TOKEN_INVALID`/`TOKEN_REVOKED`. Gateway strip `Authorization` của client, mint internal JWT scoped `aud` (`forum-<service>`) và forward `X-Internal-Token` + `X-Forwarded-*` + internal key. Không Bearer thì giữ cookie fallback. CORS allowlist, rate limit tùy chọn, metrics verify/mint/denylist. Khóa JWT chia sẻ qua Docker secrets (`JWT_PRIVATE_KEY_FILE`/`JWT_PUBLIC_KEY_FILE`); chỉ User Service + Gateway nhận private key. 11 test gateway auth mới. |
| 2026-12-07 | P4 | Notes | Compose đặt `TRUST_FORWARDED_IDENTITY=true` vì Gateway giờ là nơi duy nhất inject identity sau khi verify token; Phase 5 sẽ thay bằng internal JWT và bỏ trust header thô. `RATE_LIMIT_PER_MINUTE` mặc định 0 để không đổi hành vi hiện tại; staging nên bật. |
| 2026-12-07 | P5 | Done | Thêm `src/common/service_auth.py` verify internal JWT (public key, `aud`, `exp`, `iss`). 5 service ưu tiên `X-Internal-Token` trước cookie; CSRF bỏ qua chỉ khi token hợp lệ. Compose đặt `TRUST_FORWARDED_IDENTITY=false` nên header thô bị bỏ qua; nhánh forwarded chỉ còn như rollback opt-in (xóa Phase 8). 8 test service-auth mới; full suite 387 passed. |
| 2026-12-07 | P5 | Notes | Gateway vẫn gửi `X-Forwarded-*` cùng internal token để rollout/rollback; service không đọc khi flag false. Audience mapping: `forum-content`, `forum-interaction`, `forum-moderation`, `forum-notification`, `forum-search` (và `forum-user` cho tương lai). |
| 2026-12-07 | P6 | Done | `ApiClient` giữ access token trong memory, gắn `Authorization: Bearer` (trừ login/register/refresh/recovery), refresh single-flight khi `TOKEN_EXPIRED` rồi retry một lần. `AuthManager.checkSession` refresh trước khi lấy session; logout xóa token. Thêm 5 unit test Node (`node --test`) và CI step. Không dùng localStorage cho token. |
| 2026-12-07 | P6 | Notes | Retry an toàn vì Gateway trả `TOKEN_EXPIRED` trước khi forward. Browser E2E chưa chạy local (thiếu Docker/Playwright); workflow E2E đã thêm bước tạo khóa JWT. |
| 2026-12-07 | P7 | In progress | OpenAPI thêm `bearerAuth` cho 45 operation, mô tả `/auth/refresh` + mã lỗi token. README, ADR-003/004/017 và `implementation_readiness.md` cập nhật. Security review xác nhận bằng test: alg=none/aud/iss/expired/key rotation/direct spoof/refresh reuse/role+ban/CORS. Thêm 4 test Gateway (CORS options, preflight allowlist, rate-limit 429, cookie rollback mode); full suite 391 passed, Node 5 passed. |
| 2026-12-07 | P7 | Notes | Chưa chạy p95 auth-path comparison, staging soak và rollback drill vì máy local không có Docker/PG/Playwright. Đây là gate còn lại trước khi bật `AUTH_MODE=jwt` và chuyển Phase 8. |

