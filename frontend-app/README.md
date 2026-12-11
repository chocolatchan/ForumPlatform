# Forum Platform — React + Vite

Ứng dụng web chạy độc lập, gọi API Gateway qua `/api/v1`. Dev server mặc định
proxy đường dẫn này tới `http://localhost:8000`, giữ cookie phiên cùng origin.

```bash
cd frontend-app
npm install
npm run dev
```

Mở `http://localhost:5173`. Nếu Gateway chạy ở host/port khác, đặt
`FORUM_API_TARGET` trước khi chạy Vite, ví dụ:

```bash
FORUM_API_TARGET=http://127.0.0.1:8010 npm run dev
```

Gateway ở cổng `8000` phục vụ bản React đã build nếu `frontend-app/dist/` tồn
tại; trước đó Gateway tiếp tục hiển thị UI cũ. Để thay UI trên lần chạy local:

```bash
npm run build
# Khởi động lại Gateway nếu nó đang chạy
```

Docker build tạo bản React production tự động và phục vụ bản đó ở cổng `8000`.

## Phạm vi hiện tại

- Khôi phục session bằng refresh cookie; access token chỉ được lưu trong RAM,
  tự refresh một lần khi Gateway trả `TOKEN_EXPIRED`, và gửi CSRF token cho
  các request thay đổi dữ liệu.
- Duyệt danh mục và bài viết, tìm kiếm, xem chi tiết, ghi nhận lượt xem,
  upvote/downvote và bình luận.
- Đăng ký, xác minh OTP, đăng nhập/đăng xuất, và tạo bài viết có danh mục.
- Layout responsive cho màn hình nhỏ.

API client được giữ tương thích với `frontend/src/api.js` để tái sử dụng các
wrapper đã có cho các luồng profile, moderation, notification và admin khi
phát triển các màn hình tiếp theo.
