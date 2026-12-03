# Discord Webhooks — localhost và HTTPS cho Discord

## Chuẩn bị

Cần Windows 10/11 **x64**, PowerShell 5.1 trở lên và Internet.
Giải nén gói vào đường dẫn không dấu, ví dụ `C:\SOA_Demo`.

## Cấu hình Discord một lần

1. Tạo server và application/bot trong [Discord Developer Portal](https://discord.com/developers/applications).
2. Mời bot vào server bằng link dưới đây, thay `CLIENT_ID` bằng Application ID của bot; chọn server và hoàn tất **Authorize**:
   `https://discord.com/oauth2/authorize?client_id=CLIENT_ID&scope=bot&permissions=268520465`
3. Tạo role **Operator** (giữ quyền mặc định) và gán cho tài khoản demo, kể cả tài khoản chủ server.
4. Trong Developer Portal → application của bot → OAuth2 → Redirects, thêm `http://localhost:8000/auth/discord/callback` rồi bấm **Save Changes**.
5. Trong server → Server Settings → Integrations → Webhooks, tạo incoming webhook tại kênh nhận thông báo và sao chép URL.
6. Bật Developer Mode trong Discord để sao chép Server ID và Role ID của Operator.
7. Sao chép `.env.example` thành `.env`, điền bốn biến theo chú thích trong file rồi lưu.

## Chạy và demo

Mở PowerShell tại thư mục đã giải nén và chạy:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
```

Script tự cài công cụ/database, tạo các mục Discord còn thiếu và lưu ID vào `.env`; lần sau dùng lại ID và dữ liệu. Script mở HTTPS qua Cloudflare Quick Tunnel, đăng ký Interactions Endpoint rồi in link web và dòng `Discord HTTPS:`; không cần tài khoản Cloudflare hoặc điền thêm `.env`.

Mở `http://localhost:8000/#notifications`, đăng nhập Discord và hoàn tất họ tên. Dùng tài khoản có role Operator: **Thông báo** → soạn và gửi → kiểm tra tin ở Discord → **Lịch sử** để xem trạng thái gửi.

Giữ cửa sổ PowerShell mở; nhấn **Ctrl+C** để dừng. Chạy lại cùng lệnh để khởi động lại.
Giữ `.env` và `.local/` riêng tư, không chia sẻ hoặc xóa nếu muốn giữ cấu hình và dữ liệu.

Web và OAuth vẫn dùng localhost; HTTPS chỉ nhận nút bấm Discord, không chia sẻ giao diện/dữ liệu web. URL HTTPS đổi mỗi lần chạy và được script tự đăng ký lại. Mỗi thành viên dùng bot riêng; dừng script thì nút Discord ngừng hoạt động.
Nếu Cloudflare báo giới hạn tạo tunnel (429), chờ một lúc rồi chạy lại `setup.ps1`.
