#!/bin/bash
# YouTube 截圖 + MP3 + 逐字稿工具 啟動腳本

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"

echo "========================================"
echo "  YouTube 截圖 + MP3 + 逐字稿工具"
echo "========================================"

# 找最佳 Python 版本（優先 3.12 → 3.11 → 3.10 → python3）
PYTHON=""
for candidate in python3.12 python3.11 python3.10 python3; do
    if command -v "$candidate" &> /dev/null; then
        PYTHON="$candidate"
        break
    fi
done

if [ -z "$PYTHON" ]; then
    echo "❌ 找不到 python3，請先安裝 Python 3.10+"
    exit 1
fi

echo "🐍 使用 Python：$PYTHON ($($PYTHON --version))"

# 檢查 ffmpeg
if ! command -v ffmpeg &> /dev/null; then
    echo "❌ 找不到 ffmpeg"
    echo "   macOS:   brew install ffmpeg"
    echo "   Ubuntu:  sudo apt install ffmpeg"
    echo "   Windows: choco install ffmpeg"
    exit 1
fi

# 檢查 deno（yt-dlp 需要它來解 YouTube JS 挑戰）
if ! command -v deno &> /dev/null; then
    echo ""
    echo "📦 安裝 deno（yt-dlp 需要的 JS runtime）..."
    brew install deno 2>/dev/null || curl -fsSL https://deno.land/install.sh | sh
fi

# 建立 virtual environment（只需要第一次）
if [ ! -d "$VENV_DIR" ]; then
    echo ""
    echo "📦 首次執行，建立虛擬環境..."
    $PYTHON -m venv "$VENV_DIR"
fi

# 啟用虛擬環境
source "$VENV_DIR/bin/activate"

# 安裝/更新依賴
echo ""
echo "📦 安裝依賴套件..."
pip install --upgrade pip -q
pip install -r "$SCRIPT_DIR/requirements.txt" -q

# 確保 yt-dlp 是最新版
pip install --upgrade yt-dlp -q

# 設定 Whisper 模型大小（可選：tiny, base, small, medium, large）
# 預設 medium，中文辨識效果較好
export WHISPER_MODEL=${WHISPER_MODEL:-medium}

echo ""
echo "🚀 啟動伺服器..."
python app.py
