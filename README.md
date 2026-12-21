# Video Downloader

Ứng dụng web chạy local giúp phân tích và tải video từ nhiều nền tảng (YouTube, TikTok, Facebook, Instagram, X/Twitter, Vimeo, Bilibili...) thông qua [yt-dlp](https://github.com/yt-dlp/yt-dlp) và `ffmpeg`.

## Tính năng

- Dán URL bất kỳ được `yt-dlp` hỗ trợ → xem tiêu đề, ảnh bìa, thời lượng, nền tảng và các mức chất lượng khả dụng.
- Gom chất lượng dễ hiểu: **Tốt nhất (MP4)**, các mức độ phân giải có thật (2160p/1440p/1080p/720p/480p/360p) và **Chỉ âm thanh MP3**.
- Tự động ghép luồng video-only với audio tốt nhất bằng `ffmpeg` (xuất MP4).
- Thanh tiến độ thời gian thực qua Server-Sent Events (SSE).
- Tự động dọn file tạm sau thời gian `FILE_TTL_MINUTES`.
- Giới hạn số tác vụ tải đồng thời (`MAX_CONCURRENT_DOWNLOADS`), giới hạn dung lượng/thời lượng, rate limit theo IP và chặn SSRF.
- Giao diện responsive hỗ trợ dark mode theo hệ thống.

## Yêu cầu

- Python **3.11+**
- **ffmpeg** (cần để ghép video/audio chất lượng cao và xuất MP3)

### Cài đặt `ffmpeg`

- **Windows:**
  ```powershell
  winget install Gyan.FFmpeg
  ```
  (hoặc dùng Chocolatey: `choco install ffmpeg`, sau đó mở lại terminal)
- **macOS:**
  ```bash
  brew install ffmpeg
  ```
- **Ubuntu / Debian:**
  ```bash
  sudo apt update && sudo apt install -y ffmpeg
  ```

Kiểm tra cài đặt:
```bash
ffmpeg -version
```

## Cài đặt và chạy

1. Tạo và kích hoạt môi trường ảo (khuyến nghị):
   - Windows (PowerShell):
     ```powershell
     python -m venv .venv
     .\.venv\Scripts\Activate.ps1
     ```
   - macOS / Linux:
     ```bash
     python3 -m venv .venv
     source .venv/bin/activate
     ```

2. Cài dependencies:
   ```bash
   pip install -r requirements.txt
   ```

3. (Tùy chọn) Sao chép cấu hình mẫu:
   - Windows: `Copy-Item .env.example .env`
   - macOS / Linux: `cp .env.example .env`

4. Chạy ứng dụng:
   ```bash
   uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```

5. Mở trình duyệt tại: http://127.0.0.1:8000

## Chạy bằng Docker (tùy chọn)

```bash
docker compose up --build
```

Sau đó mở http://127.0.0.1:8000. Thư mục `./downloads` sẽ được mount vào container.

## Cấu hình (`.env`)

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `HOST` | `127.0.0.1` | Địa chỉ bind |
| `PORT` | `8000` | Cổng chạy server |
| `DOWNLOAD_DIR` | `./downloads` | Thư mục lưu tệp tạm |
| `FILE_TTL_MINUTES` | `30` | Thời gian giữ tệp tạm trước khi tự xóa |
| `MAX_CONCURRENT_DOWNLOADS` | `3` | Số tác vụ tải đồng thời tối đa |
| `MAX_FILESIZE_MB` | `2000` | Giới hạn dung lượng mỗi tệp (MB) |
| `MAX_DURATION_MIN` | `180` | Giới hạn thời lượng video (phút) |
| `RATE_LIMIT_INFO_PER_MIN` | `10` | Số request `/api/info` mỗi phút / IP |
| `RATE_LIMIT_DOWNLOAD_PER_MIN` | `3` | Số request `/api/download` mỗi phút / IP |
| `COOKIES_FILE` | *(trống)* | Đường dẫn file `cookies.txt` cho video cần đăng nhập |
| `PROXY` | *(trống)* | Proxy dạng `http://user:pass@host:port` |

## Chạy kiểm thử

```bash
pytest
```

## Cập nhật `yt-dlp`

Các nền tảng thường xuyên thay đổi API; hãy cập nhật `yt-dlp` định kỳ:

- **macOS / Linux:**
  ```bash
  ./scripts/update_ytdlp.sh
  ```
- **Windows / mọi OS:**
  ```bash
  pip install -U yt-dlp
  ```

## Xử lý sự cố thường gặp

- **Cảnh báo không tìm thấy `ffmpeg`:** Cài `ffmpeg` theo hướng dẫn phía trên, khởi động lại terminal và chạy lại server.
- **Lỗi "Video yêu cầu đăng nhập / riêng tư":** Xuất `cookies.txt` từ trình duyệt (chỉ với nội dung bạn có quyền xem) và đặt đường dẫn vào `COOKIES_FILE` trong `.env`.
- **Lỗi từ YouTube/TikTok do extractor cũ:** Chạy `pip install -U yt-dlp` rồi khởi động lại server.
- **Tải xong không ghép được MP4 hoặc thiếu âm thanh:** Kiểm tra `ffmpeg -version` và kiểm tra dung lượng ổ cứng.
- **Lỗi 400 với URL nội bộ:** Ứng dụng chặn `localhost`, IP private (`10.x`, `172.16-31.x`, `192.168.x`), `169.254.x` và scheme khác `http`/`https` để phòng chống SSRF.

## Lưu ý pháp lý

Công cụ chỉ dành cho mục đích cá nhân với nội dung bạn có quyền tải. Người dùng tự chịu trách nhiệm tuân thủ điều khoản của từng nền tảng và luật bản quyền.
