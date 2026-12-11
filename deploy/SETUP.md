# Bật chế độ web động trên VPS (một lần)

Chạy trên VPS đang host io.zenflorix.com, sau khi đã merge và `sudo deploy io.zenflorix.com` để có code mới.

1. Tạo thư mục dữ liệu (ngoài repo, vì deploy dùng `git reset --hard`):
   `sudo install -d -o app_io_zenflorix_com -m 750 /srv/io.zenflorix.com/data`
2. Tạo file biến môi trường (token dài, ngẫu nhiên):
   ```
   sudo sh -c 'cat > /srv/io.zenflorix.com/app.env <<EOF
   PORT=8080
   DATA_DIR=/srv/io.zenflorix.com/data
   SITE_URL=https://io.zenflorix.com
   AGENT_TOKEN=$(openssl rand -hex 32)
   EOF'
   sudo chmod 600 /srv/io.zenflorix.com/app.env
   sudo cat /srv/io.zenflorix.com/app.env   # lấy AGENT_TOKEN đưa cho agent
   ```
   Nếu cổng 8080 đã bị dùng, đổi PORT và sửa nginx cho khớp.
3. Cài service:
   ```
   sudo cp /srv/io.zenflorix.com/app/deploy/app-io.zenflorix.com.service /etc/systemd/system/
   sudo systemctl daemon-reload && sudo systemctl enable --now app-io.zenflorix.com
   curl -s http://127.0.0.1:8080/healthz
   ```
4. Sửa nginx của io.zenflorix.com theo `deploy/nginx-proxy.conf`, (gồm cả khối `location ^~ /uploads/` để ảnh tải lên hiện được), rồi `sudo nginx -t && sudo systemctl reload nginx`.
5. Từ giờ `sudo deploy io.zenflorix.com` sẽ khởi động lại service (vì đã có service `app-io.zenflorix.com`). Nếu script không restart, chạy thêm `sudo systemctl restart app-io.zenflorix.com`.

Dữ liệu (bài viết, khách để lại thông tin, cài đặt) nằm ở `/srv/io.zenflorix.com/data/site.db`; nên sao lưu file này.
