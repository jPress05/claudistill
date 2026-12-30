#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DISPLAY_NAME="Claude Session Extractor"
EXECUTABLE_NAME="ClaudeSessionExtractor"
BUNDLE_ID="io.github.jpress05.ClaudeSessionExtractor"
VERSION="1.0.0"
BUILD_NUMBER="1"

BUILD_DIR="$ROOT_DIR/build"
APP_BUNDLE="$BUILD_DIR/$APP_DISPLAY_NAME.app"
INSTALL_TO_APPLICATIONS=false
UNIVERSAL=false
CREATE_ZIP=false

for arg in "$@"; do
  case "$arg" in
    --install)
      INSTALL_TO_APPLICATIONS=true
      ;;
    --universal)
      UNIVERSAL=true
      ;;
    --zip)
      CREATE_ZIP=true
      ;;
    *)
      echo "Usage: $(basename "$0") [--install] [--universal] [--zip]" >&2
      exit 1
      ;;
  esac
done

cd "$ROOT_DIR"
SWIFT_BUILD_FLAGS=(
  -c release
  -Xswiftc -debug-prefix-map -Xswiftc "$ROOT_DIR=."
  -Xswiftc -file-prefix-map -Xswiftc "$ROOT_DIR=."
  -Xcc "-ffile-prefix-map=$ROOT_DIR=."
)
if [[ "$UNIVERSAL" == true ]]; then
  echo "==> Building universal release binary (arm64 + x86_64)..."
  swift build "${SWIFT_BUILD_FLAGS[@]}" --arch arm64 --arch x86_64
  BIN_DIR="$(swift build -c release --arch arm64 --arch x86_64 --show-bin-path)"
else
  echo "==> Building release binary with SwiftPM..."
  swift build "${SWIFT_BUILD_FLAGS[@]}"
  BIN_DIR="$(swift build -c release --show-bin-path)"
fi

BIN_PATH="$BIN_DIR/$EXECUTABLE_NAME"
if [[ ! -x "$BIN_PATH" ]]; then
  echo "Error: Built executable not found at $BIN_PATH" >&2
  exit 1
fi

echo "==> Generating app icon..."
ICONSET_DIR="$BUILD_DIR/AppIcon.iconset"
ICNS_PATH="$BUILD_DIR/AppIcon.icns"
mkdir -p "$BUILD_DIR"
swift "$ROOT_DIR/scripts/generate_icon.swift" "$ICONSET_DIR"
iconutil -c icns "$ICONSET_DIR" -o "$ICNS_PATH"
rm -rf "$ICONSET_DIR"

echo "==> Assembling $APP_DISPLAY_NAME.app..."
rm -rf "$APP_BUNDLE"
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"

cp "$BIN_PATH" "$APP_BUNDLE/Contents/MacOS/$EXECUTABLE_NAME"
chmod +x "$APP_BUNDLE/Contents/MacOS/$EXECUTABLE_NAME"

echo "==> Stripping debug and local symbols..."
strip -S -x "$APP_BUNDLE/Contents/MacOS/$EXECUTABLE_NAME"

while IFS= read -r rpath; do
  [[ -z "$rpath" ]] && continue
  if [[ "$rpath" == /Applications/Xcode* || "$rpath" == /Library/Developer/* || "$rpath" == /Users/* ]]; then
    install_name_tool -delete_rpath "$rpath" "$APP_BUNDLE/Contents/MacOS/$EXECUTABLE_NAME"
  fi
done < <(otool -l "$APP_BUNDLE/Contents/MacOS/$EXECUTABLE_NAME" | awk '/cmd LC_RPATH/{flag=1; next} flag && /path /{print $2; flag=0}' | sort -u)

if [[ "$UNIVERSAL" == true ]]; then
  lipo -info "$APP_BUNDLE/Contents/MacOS/$EXECUTABLE_NAME"
fi

cp "$ROOT_DIR/bridge/session_bridge.py" "$APP_BUNDLE/Contents/Resources/session_bridge.py"
chmod +x "$APP_BUNDLE/Contents/Resources/session_bridge.py"

cp "$ICNS_PATH" "$APP_BUNDLE/Contents/Resources/AppIcon.icns"

cat > "$APP_BUNDLE/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>en</string>
    <key>CFBundleDisplayName</key>
    <string>${APP_DISPLAY_NAME}</string>
    <key>CFBundleExecutable</key>
    <string>${EXECUTABLE_NAME}</string>
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>CFBundleIdentifier</key>
    <string>${BUNDLE_ID}</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>${APP_DISPLAY_NAME}</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>${VERSION}</string>
    <key>CFBundleVersion</key>
    <string>${BUILD_NUMBER}</string>
    <key>LSApplicationCategoryType</key>
    <string>public.app-category.developer-tools</string>
    <key>LSMinimumSystemVersion</key>
    <string>14.0</string>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>NSPrincipalClass</key>
    <string>NSApplication</string>
    <key>NSSupportsAutomaticTermination</key>
    <true/>
    <key>NSSupportsSuddenTermination</key>
    <true/>
</dict>
</plist>
EOF

echo "==> Ad-hoc code signing bundle..."
codesign --force --deep --sign - "$APP_BUNDLE"
codesign --verify --deep --strict "$APP_BUNDLE"

echo "==> Verifying binary is sanitized of local paths..."
LEAK_PATTERNS=("/Users/" "$ROOT_DIR" "/Applications/Xcode")
if [[ -n "${HOME:-}" ]]; then
  LEAK_PATTERNS+=("$HOME")
fi
BIN_STRINGS="$(strings -a - < "$APP_BUNDLE/Contents/MacOS/$EXECUTABLE_NAME")"
for pat in "${LEAK_PATTERNS[@]}"; do
  if printf '%s\n' "$BIN_STRINGS" | grep -Fqi -- "$pat"; then
    echo "Error: Local path leak detected in binary matching: $pat" >&2
    exit 1
  fi
done

echo "==> Built: $APP_BUNDLE"

if [[ "$CREATE_ZIP" == true ]]; then
  ZIP_PATH="$BUILD_DIR/Claude-Session-Extractor-${VERSION}.zip"
  rm -f "$ZIP_PATH"
  echo "==> Packaging release archive..."
  ditto -c -k --norsrc --noextattr --keepParent "$APP_BUNDLE" "$ZIP_PATH"
  echo "==> Archive: $ZIP_PATH"
  shasum -a 256 "$ZIP_PATH"
fi

if [[ "$INSTALL_TO_APPLICATIONS" == true ]]; then
  DEST="/Applications/$APP_DISPLAY_NAME.app"
  echo "==> Installing to $DEST..."
  osascript -e "tell application \"$APP_DISPLAY_NAME\" to quit" >/dev/null 2>&1 || true
  sleep 0.3
  rm -rf "$DEST"
  ditto "$APP_BUNDLE" "$DEST"
  codesign --verify --deep --strict "$DEST"
  echo "==> Installed: $DEST"
fi
