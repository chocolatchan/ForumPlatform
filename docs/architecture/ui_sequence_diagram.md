# UI Interaction Sequence Diagram (Hybrid JWT / BFF)

Tài liệu tham chiếu các luồng tương tác giữa **Webpage (UI Framework)** và **API Gateway (`/api/v1`)** theo API contract tại [forum_public_api.openapi.yaml](../../src/docs/forum_public_api.openapi.yaml).

```mermaid
sequenceDiagram
    autonumber
    actor Guest as Khách (Guest)
    actor Member as Thành viên (Member)
    actor Mod as Điều hành viên (Moderator)
    actor Admin as Quản trị viên (Admin)
    participant Web as Webpage (Trình duyệt)
    participant GW as API Gateway (/api/v1)

    %% =========================================================================
    %% PHẦN 0: CƠ CHẾ QUẢN LÝ PHIÊN & TOKEN TRÊN WEBPAGE (DÙNG CHUNG MỌI TÁC NHÂN)
    %% =========================================================================
    Note over Guest,GW: PHẦN 0: Khôi phục phiên khi mở webpage / F5 & Tự động làm mới Access Token
    Guest->>Web: Mở webpage / Tải lại trang (F5) / Mở tab mới
    Web->>GW: POST /auth/refresh (Trình duyệt tự đính kèm Cookie: forum_session)
    alt Trình duyệt có cookie forum_session hợp lệ
        GW-->>Web: 200 OK (access_token mới, user, session) + Set-Cookie xoay vòng
        Web->>Web: Lưu access_token vào RAM của tab, hiển thị giao diện theo user.role
    else Không có cookie hoặc hết hạn (INVALID_REFRESH_TOKEN)
        GW-->>Web: 401 Unauthorized
        Web->>Web: Giữ trạng thái Guest trên webpage (ẩn các nút thao tác thành viên)
    end

    Member->>Web: Thực hiện thao tác trên webpage
    Web->>GW: Request + Header Authorization: Bearer <access_token>
    alt Access Token còn hạn (10 phút)
        GW-->>Web: 200 / 201 / 204 Trả dữ liệu cho webpage
    else 401 TOKEN_EXPIRED
        GW-->>Web: 401 { code: "TOKEN_EXPIRED" }
        Web->>Web: Khóa hàng đợi request trên tab (isRefreshing = true)
        Web->>GW: POST /auth/refresh (Cookie: forum_session)
        alt Refresh thành công
            GW-->>Web: 200 OK (access_token mới) + Set-Cookie mới
            Web->>Web: Cập nhật RAM của tab & mở khóa hàng đợi
            Web->>GW: Gửi lại request ban đầu với Bearer <access_token_mới>
            GW-->>Web: 200 / 201 / 204 Thành công
        else 401 TOKEN_REVOKED / REFRESH_TOKEN_REUSED
            GW-->>Web: 401 Phiên đã bị thu hồi
            Web->>Web: Xóa access_token trong RAM, chuyển webpage về trang Đăng nhập
        end
    end

    %% =========================================================================
    %% PHẦN 1: TÁC NHÂN GUEST (KHÁCH CHƯA ĐĂNG NHẬP TRÊN WEBPAGE)
    %% =========================================================================
    Note over Guest,GW: PHẦN 1: Tác nhân Guest — Duyệt web, Tìm kiếm, Đăng ký, Đăng nhập & Quên mật khẩu
    Guest->>Web: Truy cập trang chủ / Chọn danh mục trên webpage
    par Tải dữ liệu trang chủ
        Web->>GW: GET /categories
        Web->>GW: GET /threads?sort=newest&limit=20
    end
    GW-->>Web: 200 OK (Danh mục & Danh sách chủ đề)

    Guest->>Web: Nhập từ khóa vào thanh tìm kiếm trên webpage
    Web->>GW: GET /search/suggestions?q=...
    GW-->>Web: 200 OK (Gợi ý từ khóa)
    Web->>GW: GET /search?q=...&sort=relevance
    GW-->>Web: 200 OK (Danh sách kết quả tìm kiếm)

    Guest->>Web: Bấm mở trang chi tiết một chủ đề
    par Tải nội dung trang chi tiết & Ghi nhận lượt xem
        Web->>GW: GET /threads/{thread_id}
        Web->>GW: GET /threads/{thread_id}/comments
        Web->>GW: POST /threads/{thread_id}/view
    end
    GW-->>Web: 200 OK (Chi tiết chủ đề + Bình luận) & 204 No Content (View)

    Guest->>Web: Điền form đăng ký trên webpage (username, email, password)
    Web->>GW: POST /auth/register
    GW-->>Web: 202 Accepted (pending_verification - phản hồi trung tính)
    Web->>Guest: Hiển thị ô nhập OTP 6 số (nút Gửi lại gọi POST /auth/register/resend-otp)
    Guest->>Web: Nhập mã OTP & bấm Xác nhận
    Web->>GW: POST /auth/register/verify { email, otp }
    GW-->>Web: 201 Created (UserPublic) -> Chuyển sang trang Đăng nhập

    Guest->>Web: Điền form đăng nhập trên webpage (login, password)
    Web->>GW: POST /auth/login
    GW-->>Web: 200 OK (access_token, user, session) + Set-Cookie: forum_session (HttpOnly)
    Web->>Web: Lưu access_token vào RAM của tab, chuyển giao diện sang Member/Mod/Admin

    Guest->>Web: Mở trang Quên mật khẩu & nhập email
    Web->>GW: POST /auth/recovery/request { email }
    GW-->>Web: 202 Accepted
    Guest->>Web: Nhập mã OTP khôi phục
    Web->>GW: POST /auth/recovery/verify { email, otp }
    GW-->>Web: 200 OK { reset_token, expires_at }
    Guest->>Web: Nhập mật khẩu mới & lưu
    Web->>GW: POST /auth/recovery/reset { reset_token, new_password }
    GW-->>Web: 204 No Content -> Chuyển webpage về trang Đăng nhập

    %% =========================================================================
    %% PHẦN 2: TÁC NHÂN MEMBER (THÀNH VIÊN ĐÃ ĐĂNG NHẬP)
    %% =========================================================================
    Note over Member,GW: PHẦN 2: Tác nhân Member — Đăng bài, Tương tác, Thông báo, Báo cáo & Hồ sơ
    Member->>Web: Chọn tệp ảnh từ máy tính trên trang tạo bài viết (JPG/PNG/WebP <= 2MB)
    Web->>GW: POST /uploads/images (Bearer, multipart/form-data)
    GW-->>Web: 201 Created { id: image_id, status: "pending" }
    Member->>Web: Nhập tiêu đề, nội dung, tags và bấm Đăng bài
    Web->>Web: Tạo UUID cho header Idempotency-Key
    Web->>GW: POST /threads (Bearer, Idempotency-Key, body + image_ids)
    GW-->>Web: 201 Created (Thread) -> Điều hướng tới webpage chi tiết bài viết

    Member->>Web: Nhập bình luận / trả lời trên webpage
    Web->>GW: POST /threads/{thread_id}/comments (Bearer, Idempotency-Key)
    GW-->>Web: 201 Created (Comment)
    Member->>Web: Bấm nút Upvote / Downvote hoặc Lưu bài viết (Bookmark)
    Web->>GW: PUT /threads/{thread_id}/vote { value: 1 } (hoặc PUT .../bookmark)
    GW-->>Web: 200 OK (Cập nhật điểm vote / trạng thái bookmark trên giao diện)
    Member->>Web: Bấm chọn câu trả lời hay nhất (nếu là tác giả bài viết)
    Web->>GW: PUT /threads/{thread_id}/best-answer { comment_id }
    GW-->>Web: 200 OK (Thread)

    Web->>GW: GET /notifications/unread-count (Bearer)
    GW-->>Web: 200 OK { unread_count } -> Hiển thị badge số thông báo trên thanh điều hướng
    Member->>Web: Mở danh sách thông báo & bấm Đánh dấu đã đọc
    Web->>GW: GET /notifications -> PATCH /notifications/{id}/read (hoặc POST /notifications/read-all)
    GW-->>Web: 200 OK / 204 No Content

    Member->>Web: Mở hộp thoại Báo cáo vi phạm (thread / comment / account)
    Web->>GW: POST /reports (Bearer, Idempotency-Key)
    GW-->>Web: 201 Created (Report)

    Member->>Web: Mở trang Cài đặt hồ sơ, cập nhật bio hoặc đổi avatar
    Web->>GW: PATCH /profile (hoặc POST /uploads/images -> PUT /profile/avatar)
    GW-->>Web: 200 OK (UserProfileOwn)
    Member->>Web: Đổi mật khẩu trên trang Bảo mật
    Web->>GW: POST /profile/change-password { current_password, new_password }
    GW-->>Web: 204 No Content (Các phiên trên trình duyệt/thiết bị khác bị revoke ngay)
    Member->>Web: Bấm Đăng xuất trên thanh điều hướng webpage
    Web->>GW: POST /auth/logout (Bearer + Cookie: forum_session)
    GW-->>Web: 204 No Content (Revoke sid & xóa cookie trên trình duyệt)
    Web->>Web: Xóa access_token khỏi RAM, đưa webpage về giao diện Guest

    %% =========================================================================
    %% PHẦN 3: TÁC NHÂN MODERATOR (ĐIỀU HÀNH VIÊN)
    %% =========================================================================
    Note over Mod,GW: PHẦN 3: Tác nhân Moderator — Ghim/Khóa bài, Xử lý báo cáo & Audit Log
    Mod->>Web: Bấm Ghim bài hoặc Khóa bình luận trên trang chi tiết chủ đề
    par Cập nhật trạng thái chủ đề
        Web->>GW: PUT /threads/{thread_id}/pin { is_pinned: true }
        Web->>GW: PUT /threads/{thread_id}/lock { is_locked: true }
    end
    GW-->>Web: 200 OK (Cập nhật trạng thái trên webpage)

    Mod->>Web: Mở trang Hàng đợi kiểm duyệt (Moderation Queue)
    Web->>GW: GET /moderation/reports?status=pending&limit=20 (Bearer)
    GW-->>Web: 200 OK (Danh sách báo cáo chờ xử lý)
    Mod->>Web: Bấm xem chi tiết & nhận xử lý báo cáo
    Web->>GW: GET /moderation/reports/{report_id}
    GW-->>Web: 200 OK (Chi tiết Report)
    Web->>GW: PATCH /moderation/reports/{report_id} (Chuyển trạng thái sang reviewing)
    alt Chưa có Moderator khác nhận
        GW-->>Web: 200 OK (status: "reviewing")
    else Đã có Moderator khác nhận trước
        GW-->>Web: 409 Conflict -> Webpage báo đã có người xử lý và tải lại danh sách
    end
    Mod->>Web: Chọn hành động xử lý (soft_delete, ban, lock, dismiss_report) + lý do
    Web->>GW: POST /moderation/reports/{report_id}/actions { action, reason, metadata }
    GW-->>Web: 200 OK (ModerationAction, báo cáo chuyển sang actioned/dismissed)

    Mod->>Web: Thực hiện khóa/ẩn nội dung hoặc ban tài khoản trực tiếp trên webpage
    Web->>GW: POST /moderation/actions { action, target_type, target_id, reason }
    GW-->>Web: 200 OK (ModerationAction)
    Mod->>Web: Mở trang Nhật ký kiểm duyệt (Audit Log)
    Web->>GW: GET /moderation/actions?target_type=...&limit=20
    GW-->>Web: 200 OK (Danh sách lịch sử kiểm duyệt)

    %% =========================================================================
    %% PHẦN 4: TÁC NHÂN ADMIN (QUẢN TRỊ VIÊN)
    %% =========================================================================
    Note over Admin,GW: PHẦN 4: Tác nhân Admin — Quản trị danh mục & Phân quyền người dùng
    Admin->>Web: Mở trang Quản trị danh mục trên webpage
    Web->>GW: GET /categories (Bearer)
    GW-->>Web: 200 OK (Danh sách Category)
    Admin->>Web: Tạo danh mục mới
    Web->>GW: POST /admin/categories { name, slug, description, sort_order }
    GW-->>Web: 201 Created (Category)
    Admin->>Web: Chỉnh sửa tên hoặc ẩn danh mục
    Web->>GW: PATCH /admin/categories/{category_id} { name, is_hidden }
    GW-->>Web: 200 OK (Category)

    Admin->>Web: Mở trang Quản lý người dùng & lọc theo từ khóa / vai trò
    Web->>GW: GET /admin/users?search=...&role=member&limit=20 (Bearer)
    GW-->>Web: 200 OK (Danh sách UserAdminView: email, role, is_banned)
    Admin->>Web: Thay đổi vai trò người dùng (member / moderator / admin)
    Web->>GW: PATCH /admin/users/{user_id}/role { role: "moderator" }
    GW-->>Web: 200 OK (UserAdminView - Gateway đưa sid của user bị đổi role vào denylist ngay lập tức)
```
