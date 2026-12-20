#!/usr/bin/env bash
# 在全新的 AutoDL GPU 实例上一键准备好云端引擎目录（默认 /root/autodl-tmp/gozl）
# 用法（在 AutoDL 的 JupyterLab / WebShell 终端里）：
#   bash setup_autodl_gozl.sh
# 可选环境变量：
#   GOZL_DIR=/root/autodl-tmp/gozl   MODEL=b28|b18   KG_VER=v1.19.0
# 说明：下载 KataGo CUDA 12.8（AppImage 解包为 squashfs-root/AppRun）+ 教师网 b28（最强，271MB）
#       + 写入 analysis_web.cfg。可重复执行（已就绪的步骤自动跳过）。
set -euo pipefail

GOZL_DIR="${GOZL_DIR:-/root/autodl-tmp/gozl}"
KG_VER="${KG_VER:-v1.19.0}"
MODEL_NAME="${MODEL:-b28}"

KG_PKG="katago-${KG_VER}-cuda12.8-cudnn9.8.0-linux-x64+bs50.zip"
KG_URL="https://github.com/lightvector/KataGo/releases/download/${KG_VER}/${KG_PKG}"
KG_MIRROR="https://gh-proxy.com/${KG_URL}"

case "$MODEL_NAME" in
  b28)
    MODEL_FILE="teacher_b28.bin.gz"
    MODEL_URL="https://media.katagotraining.org/uploaded/networks/models/kata1/kata1-b28c512nbt-s13255194368-d5935380940.bin.gz"
    MODEL_SIZE=271440852
    ;;
  b18)
    MODEL_FILE="teacher_b18.bin.gz"
    MODEL_URL="https://media.katagotraining.org/uploaded/networks/models/kata1/kata1-b18c384nbt-s9996604416-d4316597426.bin.gz"
    MODEL_SIZE=97898094
    ;;
  *)
    echo "MODEL 只能是 b28 或 b18（当前：$MODEL_NAME）" >&2
    exit 2
    ;;
esac

fetch() {  # fetch <url> <out>
  local url="$1" out="$2"
  if command -v curl >/dev/null 2>&1; then
    curl -fL --retry 3 --connect-timeout 20 --max-time 900 -o "$out" "$url"
  else
    wget -O "$out" "$url"
  fi
}

fetch_with_mirror() {  # fetch_with_mirror <url> <mirror> <out>
  local url="$1" mirror="$2" out="$3"
  if ! fetch "$url" "$out"; then
    echo "[WARN] 直连下载失败，改用镜像重试……" >&2
    fetch "$mirror" "$out"
  fi
}

size_of() { stat -c%s "$1" 2>/dev/null || echo 0; }

mkdir -p "$GOZL_DIR/third_party/katago_gpu" "$GOZL_DIR/models" "$GOZL_DIR/logs"
echo "[1/3] KataGo CUDA ${KG_VER} ……"
KG_DIR="$GOZL_DIR/third_party/katago_gpu"
if [ ! -x "$KG_DIR/squashfs-root/AppRun" ]; then
  rm -rf "$KG_DIR/katago.zip" "$KG_DIR/katago" "$KG_DIR/squashfs-root"
  fetch_with_mirror "$KG_URL" "$KG_MIRROR" "$KG_DIR/katago.zip"
  (
    cd "$KG_DIR"
    if command -v unzip >/dev/null 2>&1; then
      unzip -oq katago.zip
    else
      python3 -m zipfile -e katago.zip .
    fi
    chmod +x katago
    # v1.19.0 的 Linux katago 是 AppImage；容器无 FUSE，必须解包后跑 squashfs-root/AppRun
    ./katago --appimage-extract >/dev/null
    rm -f katago.zip
  )
fi
if [ ! -x "$KG_DIR/squashfs-root/AppRun" ]; then
  echo "[FAIL] 未找到 $KG_DIR/squashfs-root/AppRun" >&2
  exit 1
fi

echo "[2/3] 教师网络 ${MODEL_NAME}（${MODEL_SIZE} 字节）……"
MODEL_PATH="$GOZL_DIR/models/$MODEL_FILE"
if [ ! -f "$MODEL_PATH" ] || [ "$(size_of "$MODEL_PATH")" != "$MODEL_SIZE" ]; then
  rm -f "$MODEL_PATH" "$MODEL_PATH.part"
  if command -v curl >/dev/null 2>&1; then
    curl -fL --retry 3 --connect-timeout 20 --max-time 1800 -C - -o "$MODEL_PATH.part" "$MODEL_URL"
  else
    wget -c -O "$MODEL_PATH.part" "$MODEL_URL"
  fi
  if [ "$(size_of "$MODEL_PATH.part")" != "$MODEL_SIZE" ]; then
    echo "[FAIL] 模型大小不对：期望 $MODEL_SIZE，实际 $(size_of "$MODEL_PATH.part")" >&2
    exit 1
  fi
  mv "$MODEL_PATH.part" "$MODEL_PATH"
fi

echo "[3/3] 写入分析配置 analysis_web.cfg ……"
cat > "$GOZL_DIR/analysis_web.cfg" <<EOF
logDir = $GOZL_DIR/logs
reportAnalysisWinratesAs = SIDETOMOVE
numAnalysisThreads = 1
numSearchThreadsPerAnalysisThread = 16
nnMaxBatchSize = 32
numNNServerThreadsPerModel = 1
maxVisits = 4000
nnCacheSizePowerOfTwo = 21
nnRandomize = true
cudaDeviceToUse = 0
EOF

if command -v nvidia-smi >/dev/null 2>&1; then
  echo "--- GPU: $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | head -n 1) ---"
fi
echo "--- 自检 AppRun version ---"
"$KG_DIR/squashfs-root/AppRun" version 2>&1 | head -n 6 || true
echo
echo "[OK] 云端引擎目录已就绪：$GOZL_DIR"
echo "  KataGo : $KG_DIR/squashfs-root/AppRun"
echo "  模型   : $MODEL_PATH ($(size_of "$MODEL_PATH") 字节)"
echo "  配置   : $GOZL_DIR/analysis_web.cfg"
echo "下一步：把 AutoDL 的 SSH 主机/端口/密码填进对弈台网页「⚙ 对局参数 → ☁ 云端 GPU（SSH）」并保存。"
