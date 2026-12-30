# Video Downloader

Ứng dụng web chạy local giúp phân tích và tải video từ nhiều nền tảng (YouTube, TikTok, Facebook, Instagram, X/Twitter, Vimeo, Bilibili...) thông qua [yt-dlp](https://github.com/yt-dlp/yt-dlp) và `ffmpeg`.

## Tính năng

- Dán URL bất kỳ được `yt-dlp` hỗ trợ → xem tiêu đề, ảnh bìa, thời lượng, nền tảng và các mức chất lượng khả dụng.
- Gom chất lượng dễ hiểu: **Tốt nhất (MP4)**, các mức độ phân giải có thật (2160p/1440p/1080p/720p/480p/360p) và **Chỉ âm thanh MP3**.
- Tự động ghép luồng video-only với audio tốt nhất bằng `ffmpeg` (xuất MP4).
- Chọn tốc độ phát khi lưu (0.5x – 2x), giữ nguyên cao độ giọng nói; áp dụng cho cả MP4 và MP3 (cần `ffmpeg`).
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

## Chạy nhanh bằng file

### 1. Chuẩn bị (chỉ làm một lần)

- Cài **Python 3.11+** từ https://www.python.org/downloads/ (Windows: nhớ tick **Add python.exe to PATH**).
- Cài **ffmpeg**, rồi đóng và mở lại terminal:
  - Windows: `winget install Gyan.FFmpeg`
  - macOS: `brew install ffmpeg`
  - Ubuntu / Debian: `sudo apt update && sudo apt install -y ffmpeg`

### 2. Chạy

Mở terminal trong thư mục project (thư mục có file `run.bat` / `run.sh`):

- **Windows:** `.\run.bat` (hoặc nhấp đúp file `run.bat`)
- **macOS / Linux:** `bash run.sh`

Lần đầu file sẽ tự tạo môi trường ảo `.venv` và cài thư viện nên hơi lâu.

### 3. Sử dụng

1. Mở http://127.0.0.1:8000
2. Dán link video rồi bấm **Phân tích**.
3. Chọn chất lượng và tốc độ phát (0.5x – 2x).
4. Bấm **Tải về**, chờ xong rồi bấm **Lưu tệp về máy**.

Tốc độ khác 1x cần mã hoá lại video nên sẽ lâu hơn.

Dừng ứng dụng: nhấn `Ctrl+C` trong terminal.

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

## Deploy lên Render (Docker)

1. Đẩy mã nguồn lên một repository trên GitHub (hoặc GitLab/Bitbucket). Đảm bảo `.gitignore` đã loại trừ `.env`, `cookies.txt` và `downloads/`.
2. Đăng nhập [Render](https://render.com) → chọn **New +** → **Web Service**.
3. Kết nối repository vừa đẩy lên.
4. Trong phần cấu hình dịch vụ:
   - **Runtime:** chọn **Docker** (Render sẽ tự dùng `Dockerfile` đã cài sẵn `ffmpeg` và đọc cổng từ biến môi trường `PORT`).
   - **Health Check Path:** `/api/health` (endpoint này luôn mở công khai, không cần mật khẩu).
   - **Instance Type:** chọn gói phù hợp (gói Free dùng ổ đĩa tạm và sẽ tự ngủ khi không có truy cập).
5. Mở mục **Environment Variables** và thêm:
   - `ACCESS_PASSWORD` *(rất khuyến nghị khi deploy công khai)*: mật khẩu truy cập giao diện và API. Giá trị được so sánh chính xác, bao gồm cả khoảng trắng ở đầu/cuối. Nếu để trống/không đặt, ứng dụng chạy mở như bình thường.
   - Các biến tùy chọn khác: `FILE_TTL_MINUTES` (ví dụ `15`), `MAX_FILESIZE_MB` (ví dụ `500`), `MAX_CONCURRENT_DOWNLOADS` (ví dụ `2`), `RATE_LIMIT_INFO_PER_MIN`, `RATE_LIMIT_DOWNLOAD_PER_MIN`, `PROXY`.
6. Nhấn **Create Web Service** và chờ Render build Docker image và deploy.
7. Mở URL `https://<ten-service>.onrender.com` để sử dụng.

> **Lưu ý quan trọng về YouTube trên server/cloud:**
> YouTube thường xuyên chặn hoặc yêu cầu xác thực bot (*"Sign in to confirm you're not a bot"*, HTTP `403`/`429`) đối với các dải IP của datacenter/cloud (bao gồm Render). Do đó, trên server công khai một số video YouTube có thể không phân tích hoặc tải được dù trên máy cá nhân vẫn chạy bình thường. Bạn có thể:
> - Chạy ứng dụng local trên máy cá nhân để ổn định nhất.
> - Hoặc dùng biến môi trường `PROXY` (proxy dân cư hợp lệ) / `COOKIES_FILE` (secret file trên Render, chỉ dùng với tài khoản và nội dung bạn có quyền truy cập).
> - Đồng thời lưu ý rằng gói miễn phí của Render có bộ nhớ/ổ đĩa tạm hạn chế, nên không nên tải video quá lớn; các file tạm trong `downloads/` cũng sẽ bị xóa khi container khởi động lại.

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
| `ACCESS_PASSWORD` | *(trống)* | Mật khẩu khóa giao diện & API (để trống = không yêu cầu mật khẩu); giữ nguyên khoảng trắng nếu có |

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


mk: downloadVideosMP4@@
