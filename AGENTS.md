# Hướng dẫn cho agent quản lý website Zenflorix

Website chạy bằng `server/app.py` (Python, SQLite). Agent quản lý nội dung qua Agent API, không sửa file trên VPS.

- Gốc API: `https://io.zenflorix.com/api/agent/` , header `Authorization: Bearer <AGENT_TOKEN>`.
- Xem đầy đủ lệnh: `GET /api/agent/help`.
- Việc agent được làm: viết/sửa/đăng bài blog (`/blog/`), tải ảnh lên (`POST /api/agent/images`), xem và phân loại khách để lại thông tin (`leads`), đặt banner thông báo, xem nhật ký thao tác.
- Quy tắc: bài mới để `draft`, chỉ `published` sau khi chủ web duyệt; không ghi giá lên web (khách liên hệ để báo giá); đánh dấu spam là `spam`; không đưa thông tin cá nhân của khách vào bài viết; không đổi nội dung các trang pháp lý.
- Trang tĩnh (trang chủ, dịch vụ, quy trình...) sửa qua Pull Request vào repo, không qua API.

## Ảnh trong blog
- Ảnh đại diện: tải ảnh lên (PNG/JPG/WebP/GIF, tối đa 5MB, nên tỷ lệ 16:9, rộng 1200px) rồi đặt `cover` = url trả về và `cover_alt` = mô tả ngắn. Ảnh hiện ở đầu bài, thẻ danh sách blog, trang chủ và khi chia sẻ.
- Khung ảnh trong bài: một dòng riêng `![mô tả ảnh](/uploads/xxx.jpg "Chú thích hiển thị dưới ảnh")` (chú thích có thể bỏ).
- Chỉ dùng ảnh Zenflorix có quyền sử dụng; không đưa ảnh có mặt hoặc thông tin cá nhân của khách khi chưa được đồng ý.
