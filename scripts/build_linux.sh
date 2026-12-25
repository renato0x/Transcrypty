#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

VER="$(python3 -c 'import version; print(version.VERSION)')"
ARCH="x64"

echo "=== Building Transcrypty ${VER} for Linux (${ARCH}) ==="

python3 logo_source.py

rm -rf build dist Transcrypty.AppDir
pyinstaller --noconfirm Transcrypty.spec

TAR_NAME="Transcrypty_v${VER}_Linux_${ARCH}.tar.gz"
rm -f "${TAR_NAME}" "${TAR_NAME}.sha256"
tar -C dist -czf "${TAR_NAME}" Transcrypty
TAR_HASH="$(sha256sum "${TAR_NAME}" | awk '{print $1}')"
printf "%s  %s" "${TAR_HASH}" "${TAR_NAME}" > "${TAR_NAME}.sha256"
echo "Built ${TAR_NAME}"

# Build AppImage via appimagetool
APPDIR="Transcrypty.AppDir"
mkdir -p "${APPDIR}/usr/bin" "${APPDIR}/usr/share/icons/hicolor/256x256/apps"
cp -R dist/Transcrypty/* "${APPDIR}/usr/bin/"
cp logo.png "${APPDIR}/transcrypty.png"
cp logo.png "${APPDIR}/usr/share/icons/hicolor/256x256/apps/transcrypty.png"

cat > "${APPDIR}/transcrypty.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Transcrypty
Comment=Private, instant voice typing
Exec=Transcrypty
Icon=transcrypty
Categories=Utility;Audio;
Terminal=false
EOF

cat > "${APPDIR}/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "$0")")"
exec "${HERE}/usr/bin/Transcrypty" "$@"
EOF
chmod +x "${APPDIR}/AppRun"

APPIMAGE_NAME="Transcrypty_v${VER}_Linux_${ARCH}.AppImage"
rm -f "${APPIMAGE_NAME}" "${APPIMAGE_NAME}.sha256"

if command -v appimagetool >/dev/null 2>&1; then
  TOOL="appimagetool"
else
  TOOL="./appimagetool-x86_64.AppImage"
  if [[ ! -f "${TOOL}" ]]; then
    curl -fL "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage" -o "${TOOL}"
    chmod +x "${TOOL}"
  fi
fi

ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "${TOOL}" "${APPDIR}" "${APPIMAGE_NAME}"
IMG_HASH="$(sha256sum "${APPIMAGE_NAME}" | awk '{print $1}')"
printf "%s  %s" "${IMG_HASH}" "${APPIMAGE_NAME}" > "${APPIMAGE_NAME}.sha256"

rm -rf "${APPDIR}"
echo "=== SUCCESS: ${APPIMAGE_NAME} + ${TAR_NAME} ==="
