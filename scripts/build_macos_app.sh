#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_NAME="LocalPMJ"
OUT_APP="${ROOT_DIR}/dist/${APP_NAME}.app"

rm -rf "${OUT_APP}"
mkdir -p "${OUT_APP}/Contents/MacOS"
mkdir -p "${OUT_APP}/Contents/Resources/app"

echo "Compiling ${APP_NAME} Swift WKWebView shell..."
swiftc -O \
  -target arm64-apple-macosx13.0 \
  -framework Cocoa \
  -framework WebKit \
  "${ROOT_DIR}/macos/LocalPMJApp.swift" \
  -o "${OUT_APP}/Contents/MacOS/${APP_NAME}"

cat > "${OUT_APP}/Contents/Info.plist" << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleExecutable</key>
  <string>LocalPMJ</string>
  <key>CFBundleIdentifier</key>
  <string>com.localpmj.desktop</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>LocalPMJ</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>1.0.0</string>
  <key>CFBundleVersion</key>
  <string>1</string>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSAppTransportSecurity</key>
  <dict>
    <key>NSAllowsLocalNetworking</key>
    <true/>
  </dict>
</dict>
</plist>
EOF

cp "${ROOT_DIR}/server.py" "${OUT_APP}/Contents/Resources/app/"
cp -R "${ROOT_DIR}/pmj_engine" "${OUT_APP}/Contents/Resources/app/"
cp -R "${ROOT_DIR}/ui" "${OUT_APP}/Contents/Resources/app/"
cp -R "${ROOT_DIR}/sample_data" "${OUT_APP}/Contents/Resources/app/"

echo "Built ${OUT_APP} successfully."
