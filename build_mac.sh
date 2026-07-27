#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv is required. Install it first, then run this script again."
  exit 1
fi

echo "Building ZooScan Validator.app…"
uv sync --extra dev
uv run pyinstaller \
  --noconfirm \
  --clean \
  --windowed \
  --name "ZooScan Validator" \
  --icon "resources/ZooScanValidator.icns" \
  --add-data "resources/ZooScanValidator.png:resources" \
  --osx-bundle-identifier "org.zooscan.validator" \
  --paths src \
  --collect-all PySide6 \
  --hidden-import zooscan_validator.ui \
  src/zooscan_validator/__main__.py

# Ad-hoc signing prevents Finder/Gatekeeper from rejecting modified local bundles.
codesign --force --deep --sign - "dist/ZooScan Validator.app"

# Remove quarantine metadata inherited from a downloaded ZIP when possible.
xattr -dr com.apple.quarantine "dist/ZooScan Validator.app" 2>/dev/null || true

echo
echo "Built successfully: dist/ZooScan Validator.app"
echo "Opening the app now…"
open "dist/ZooScan Validator.app"
