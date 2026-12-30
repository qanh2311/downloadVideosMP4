## Lệnh chạy project (Commands)

### 1. Clone project

```powershell
git clone <repository-url>
cd <project-folder>
```

### 2. Tạo môi trường ảo Python

```powershell
python -m venv .venv
```

### 3. Kích hoạt môi trường ảo

```powershell
.\.venv\Scripts\Activate.ps1
```

Nếu PowerShell không cho phép chạy script:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

### 4. Cài đặt thư viện

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 5. Kiểm tra FFmpeg

```powershell
ffmpeg -version
```

### 6. Chạy ứng dụng

```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Truy cập:

```text
http://127.0.0.1:8000
```

### 7. Chạy kiểm thử

```powershell
pytest
```

### 8. Cập nhật yt-dlp

```powershell
pip install -U yt-dlp
```

### 9. Dừng ứng dụng

```powershell
Ctrl + C
```

### 10. Chạy nhanh bằng script

```powershell
.\run.bat
```

