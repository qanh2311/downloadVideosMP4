(() => {
  "use strict";

  const authGate = document.getElementById("auth-gate");
  const authForm = document.getElementById("auth-form");
  const authPasswordInput = document.getElementById("auth-password-input");
  const togglePasswordBtn = document.getElementById("toggle-password-btn");
  const authSubmitBtn = document.getElementById("auth-submit-btn");
  const authError = document.getElementById("auth-error");
  const appContent = document.getElementById("app-content");
  const logoutBtn = document.getElementById("logout-btn");

  const form = document.getElementById("analyze-form");
  const urlInput = document.getElementById("url-input");
  const pasteBtn = document.getElementById("paste-btn");
  const analyzeBtn = document.getElementById("analyze-btn");
  const analyzeLabel = analyzeBtn.querySelector(".btn-label");
  const analyzeSpinner = analyzeBtn.querySelector(".spinner");

  const ffmpegWarning = document.getElementById("ffmpeg-warning");
  const errorBanner = document.getElementById("error-banner");
  const errorText = document.getElementById("error-text");

  const resultCard = document.getElementById("result-card");
  const videoThumb = document.getElementById("video-thumb");
  const videoDuration = document.getElementById("video-duration");
  const videoPlatform = document.getElementById("video-platform");
  const videoTitle = document.getElementById("video-title");
  const videoUploader = document.getElementById("video-uploader");

  const formatSelect = document.getElementById("format-select");
  const speedSelect = document.getElementById("speed-select");
  const downloadBtn = document.getElementById("download-btn");

  const progressSection = document.getElementById("progress-section");
  const progressStatus = document.getElementById("progress-status");
  const progressPercent = document.getElementById("progress-percent");
  const progressBarWrap = document.getElementById("progress-bar-wrap");
  const progressBar = document.getElementById("progress-bar");
  const progressSpeed = document.getElementById("progress-speed");
  const progressEta = document.getElementById("progress-eta");

  const doneSection = document.getElementById("done-section");
  const fileLink = document.getElementById("file-link");

  let currentUrl = "";
  let activeEventSource = null;

  const STATUS_LABELS = {
    queued: "Đang xếp hàng chờ lượt...",
    downloading: "Đang tải xuống...",
    processing: "Đang ghép video / chuyển đổi bằng ffmpeg...",
    speeding: "Đang đổi tốc độ phát (có thể hơi lâu)...",
    done: "Hoàn tất!",
    error: "Tải thất bại",
  };

  function showError(message) {
    errorText.textContent = message || "Đã xảy ra lỗi. Vui lòng thử lại.";
    errorBanner.classList.remove("hidden");
  }

  function hideError() {
    errorBanner.classList.add("hidden");
    errorText.textContent = "";
  }

  function setAnalyzing(loading) {
    analyzeBtn.disabled = loading;
    urlInput.disabled = loading;
    analyzeLabel.textContent = loading ? "Đang phân tích..." : "Phân tích";
    analyzeSpinner.classList.toggle("hidden", !loading);
  }

  function closeEventSource() {
    if (activeEventSource) {
      activeEventSource.close();
      activeEventSource = null;
    }
  }

  function resetProgressUI() {
    closeEventSource();
    progressSection.classList.add("hidden");
    doneSection.classList.add("hidden");
    progressBar.style.width = "0%";
    progressBar.className = "progress-bar";
    progressBarWrap.setAttribute("aria-valuenow", "0");
    progressPercent.textContent = "0%";
    progressStatus.textContent = "";
    progressSpeed.textContent = "";
    progressEta.textContent = "";
    downloadBtn.disabled = false;
    formatSelect.disabled = false;
    speedSelect.disabled = false;
  }

  function formatDuration(seconds) {
    if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds < 0) {
      return "";
    }
    const total = Math.floor(seconds);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
  }

  function formatBytes(bytes) {
    if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes <= 0) {
      return "";
    }
    const units = ["B", "KB", "MB", "GB"];
    let val = bytes;
    let i = 0;
    while (val >= 1024 && i < units.length - 1) {
      val /= 1024;
      i += 1;
    }
    return `${val.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
  }

  function formatEta(seconds) {
    if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds < 0) {
      return "";
    }
    return `Còn lại: ${formatDuration(seconds)}`;
  }

  function renderVideoInfo(info) {
    videoTitle.textContent = info.title || "Video";
    videoPlatform.textContent = info.platform || "video";

    if (info.uploader) {
      videoUploader.textContent = info.uploader;
      videoUploader.classList.remove("hidden");
    } else {
      videoUploader.classList.add("hidden");
    }

    if (info.thumbnail) {
      videoThumb.src = info.thumbnail;
      videoThumb.classList.remove("hidden");
    } else {
      videoThumb.removeAttribute("src");
      videoThumb.classList.add("hidden");
    }

    const durText = formatDuration(info.duration);
    if (durText) {
      videoDuration.textContent = durText;
      videoDuration.classList.remove("hidden");
    } else {
      videoDuration.classList.add("hidden");
    }

    formatSelect.textContent = "";
    const formats = Array.isArray(info.formats) ? info.formats : [];
    for (const fmt of formats) {
      const option = document.createElement("option");
      option.value = fmt.format_id;
      const sizeStr = formatBytes(fmt.filesize);
      option.textContent = sizeStr ? `${fmt.label} (~${sizeStr})` : fmt.label;
      formatSelect.appendChild(option);
    }

    resetProgressUI();
    resultCard.classList.remove("hidden");
  }

  async function readErrorMessage(response) {
    try {
      const data = await response.json();
      if (data && typeof data.detail === "string") {
        return data.detail;
      }
    } catch {
      // Ignore JSON parse error and fall back to status text
    }
    return `Yêu cầu thất bại (mã lỗi ${response.status}).`;
  }

  async function checkHealth() {
    try {
      const res = await fetch("/api/health");
      if (!res.ok) return;
      const data = await res.json();
      if (data && data.ffmpeg_available === false) {
        ffmpegWarning.classList.remove("hidden");
      }
    } catch {
      // Silent ignore for health check
    }
  }

  function showAuthGate(message) {
    closeEventSource();
    appContent.classList.add("hidden");
    authGate.classList.remove("hidden");
    logoutBtn.classList.add("hidden");
    if (message) {
      authError.textContent = message;
      authError.classList.remove("hidden");
    } else {
      authError.textContent = "";
      authError.classList.add("hidden");
    }
    authPasswordInput.focus();
  }

  function showAppContent(authRequired) {
    authGate.classList.add("hidden");
    authError.classList.add("hidden");
    authError.textContent = "";
    authPasswordInput.value = "";
    appContent.classList.remove("hidden");
    logoutBtn.classList.toggle("hidden", !authRequired);
  }

  async function initAuth() {
    try {
      const res = await fetch("/api/auth/status");
      if (!res.ok) {
        showAppContent(false);
        checkHealth();
        return;
      }
      const data = await res.json();
      if (data.required && !data.authenticated) {
        showAuthGate("");
      } else {
        showAppContent(Boolean(data.required));
        checkHealth();
      }
    } catch {
      showAppContent(false);
    }
  }

  togglePasswordBtn.addEventListener("click", () => {
    const showPassword = authPasswordInput.type === "password";
    authPasswordInput.type = showPassword ? "text" : "password";
    togglePasswordBtn.setAttribute("aria-label", showPassword ? "Ẩn mật khẩu" : "Hiện mật khẩu");
    togglePasswordBtn.setAttribute("title", showPassword ? "Ẩn mật khẩu" : "Hiện mật khẩu");
    togglePasswordBtn.setAttribute("aria-pressed", String(showPassword));
    authPasswordInput.focus();
  });

  authForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const password = authPasswordInput.value;
    if (!password) {
      showAuthGate("Vui lòng nhập mật khẩu truy cập.");
      return;
    }

    authSubmitBtn.disabled = true;
    authError.classList.add("hidden");
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      });

      if (!res.ok) {
        const message = await readErrorMessage(res);
        showAuthGate(message);
        return;
      }

      const data = await res.json();
      showAppContent(Boolean(data.required));
      checkHealth();
    } catch {
      showAuthGate("Không thể kết nối tới máy chủ. Vui lòng thử lại.");
    } finally {
      authSubmitBtn.disabled = false;
    }
  });

  logoutBtn.addEventListener("click", async () => {
    try {
      await fetch("/api/auth/logout", { method: "POST" });
    } catch {
      // Ignore network errors on logout
    }
    currentUrl = "";
    resultCard.classList.add("hidden");
    resetProgressUI();
    showAuthGate("");
  });

  pasteBtn.addEventListener("click", async () => {
    try {
      if (!navigator.clipboard || !navigator.clipboard.readText) {
        showError("Trình duyệt không hỗ trợ đọc bộ nhớ tạm tự động. Hãy nhấn Ctrl+V.");
        return;
      }
      const text = await navigator.clipboard.readText();
      if (text) {
        urlInput.value = text.trim();
        urlInput.focus();
      }
    } catch {
      showError("Không có quyền đọc bộ nhớ tạm. Hãy dán URL bằng Ctrl+V.");
    }
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    hideError();

    const url = urlInput.value.trim();
    if (!url) {
      showError("Vui lòng nhập URL video.");
      urlInput.focus();
      return;
    }

    closeEventSource();
    setAnalyzing(true);
    resultCard.classList.add("hidden");

    try {
      const response = await fetch("/api/info", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });

      if (response.status === 401) {
        const message = await readErrorMessage(response);
        showAuthGate(message);
        return;
      }

      if (!response.ok) {
        const message = await readErrorMessage(response);
        showError(message);
        return;
      }

      const info = await response.json();
      currentUrl = url;
      renderVideoInfo(info);
    } catch {
      showError("Không thể kết nối tới máy chủ local. Hãy kiểm tra ứng dụng đang chạy.");
    } finally {
      setAnalyzing(false);
    }
  });

  downloadBtn.addEventListener("click", async () => {
    if (!currentUrl) return;
    hideError();
    resetProgressUI();

    const formatId = formatSelect.value || "best";
    downloadBtn.disabled = true;
    formatSelect.disabled = true;
    speedSelect.disabled = true;
    progressSection.classList.remove("hidden");
    progressStatus.textContent = "Đang khởi tạo tác vụ tải...";

    try {
      const response = await fetch("/api/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: currentUrl, format_id: formatId, speed: Number(speedSelect.value) }),
      });

      if (response.status === 401) {
        const message = await readErrorMessage(response);
        resetProgressUI();
        showAuthGate(message);
        return;
      }

      if (!response.ok) {
        const message = await readErrorMessage(response);
        showError(message);
        resetProgressUI();
        return;
      }

      const { task_id: taskId } = await response.json();
      listenProgress(taskId);
    } catch {
      showError("Không thể bắt đầu tải xuống. Vui lòng thử lại.");
      resetProgressUI();
    }
  });

  function listenProgress(taskId) {
    closeEventSource();
    const es = new EventSource(`/api/progress/${encodeURIComponent(taskId)}`);
    activeEventSource = es;

    es.onmessage = (event) => {
      let data;
      try {
        data = JSON.parse(event.data);
      } catch {
        return;
      }

      const status = data.status || "queued";
      const pct = typeof data.percent === "number" ? Math.min(Math.max(data.percent, 0), 100) : 0;

      progressStatus.textContent = STATUS_LABELS[status] || status;
      progressPercent.textContent = `${pct.toFixed(1).replace(/\.0$/, "")}%`;
      progressBar.style.width = `${pct}%`;
      progressBarWrap.setAttribute("aria-valuenow", String(Math.round(pct)));

      progressSpeed.textContent = data.speed ? `Tốc độ: ${data.speed}` : "";
      progressEta.textContent = status === "downloading" ? formatEta(data.eta) : "";

      if (status === "done") {
        progressBar.classList.add("done");
        progressSpeed.textContent = "";
        progressEta.textContent = "";
        const downloadUrl = `/api/file/${encodeURIComponent(taskId)}`;
        fileLink.href = downloadUrl;
        if (data.filename) {
          fileLink.setAttribute("download", data.filename);
        } else {
          fileLink.setAttribute("download", "");
        }
        doneSection.classList.remove("hidden");
        downloadBtn.disabled = false;
        formatSelect.disabled = false;
        speedSelect.disabled = false;
        closeEventSource();
      } else if (status === "error") {
        progressBar.classList.add("error");
        showError(data.error || "Tải video thất bại.");
        downloadBtn.disabled = false;
        formatSelect.disabled = false;
        speedSelect.disabled = false;
        closeEventSource();
      }
    };

    es.onerror = () => {
      if (activeEventSource === es) {
        closeEventSource();
        showError("Mất kết nối theo dõi tiến độ tải xuống.");
        downloadBtn.disabled = false;
        formatSelect.disabled = false;
        speedSelect.disabled = false;
      }
    };
  }

  initAuth();
})();
