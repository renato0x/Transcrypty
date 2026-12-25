#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

VER="$(python3 -c 'import version; print(version.VERSION)')"
UNAME_ARCH="$(uname -m)"
if [[ "$UNAME_ARCH" == "arm64" || "$UNAME_ARCH" == "aarch64" ]]; then
  ARCH="arm64"
else
  ARCH="x64"
fi

echo "=== Building Transcrypty ${VER} for macOS (${ARCH}) ==="

python3 logo_source.py

# Build macOS .icns from logo.png
rm -rf logo.iconset logo.icns
mkdir -p logo.iconset
for s in 16 32 128 256; do
  sips -z "$s" "$s" logo.png --out "logo.iconset/icon_${s}x${s}.png" >/dev/null
  double=$((s * 2))
  sips -z "$double" "$double" logo.png --out "logo.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
sips -z 512 512 logo.png --out "logo.iconset/icon_512x512.png" >/dev/null
sips -z 1024 1024 logo.png --out "logo.iconset/icon_512x512@2x.png" >/dev/null || true
iconutil -c icns logo.iconset -o logo.icns
rm -rf logo.iconset

rm -rf build dist dmg_staging
pyinstaller --noconfirm Transcrypty.spec

DMG_NAME="Transcrypty_v${VER}_macOS_${ARCH}.dmg"
rm -f "${DMG_NAME}" "${DMG_NAME}.sha256"

mkdir -p dmg_staging
cp -R "dist/Transcrypty.app" dmg_staging/
ln -s /Applications dmg_staging/Applications

hdiutil create \
  -volname "Transcrypty ${VER}" \
  -srcfolder dmg_staging \
  -ov \
  -format UDZO \
  "${DMG_NAME}"

rm -rf dmg_staging

HASH="$(shasum -a 256 "${DMG_NAME}" | awk '{print $1}')"
printf "%s  %s" "${HASH}" "${DMG_NAME}" > "${DMG_NAME}.sha256"

echo "=== SUCCESS: ${DMG_NAME} ==="
