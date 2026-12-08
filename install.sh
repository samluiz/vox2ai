#!/usr/bin/env bash
set -euo pipefail

# One-command plug-and-play installer for vox2ai (backend service + GNOME extension)

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "[vox2ai] Installing Python package..."
if [ -x "${REPO_DIR}/.venv/bin/pip" ]; then
  "${REPO_DIR}/.venv/bin/pip" install -e "${REPO_DIR}"
else
  python3 -m pip install --user -e "${REPO_DIR}"
fi

echo ""
"${REPO_DIR}/scripts/install_backend_service.sh"

echo ""
"${REPO_DIR}/scripts/install_gnome_extension.sh"

if command -v gnome-extensions >/dev/null 2>&1; then
  gnome-extensions enable vox2ai@samluiz.com 2>/dev/null || true
fi

echo ""
echo "[vox2ai] Running health check..."
if [ -x "${REPO_DIR}/.venv/bin/vox2ai" ]; then
  "${REPO_DIR}/.venv/bin/vox2ai" doctor || true
else
  vox2ai doctor || true
fi

echo ""
echo "[vox2ai] Done! On GNOME Wayland, log out and back in once to load the extension."
echo "[vox2ai] Then press Ctrl+Space (or click the top-bar dot) to start."
