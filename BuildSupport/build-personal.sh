#!/bin/bash
# Local personal build: no sudo, package installation, upload or original checkout changes.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
    echo "需要原生 Apple Silicon macOS，請勿使用 Rosetta。" >&2; exit 1
fi
if [[ -z "${DEVELOPER_DIR:-}" && -d /Applications/Xcode.app/Contents/Developer ]]; then
    export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
fi
for tool in git python3 brew pkg-config xcodebuild xcrun meson ninja valac hdiutil ditto; do
    command -v "$tool" >/dev/null || { echo "缺少工具：$tool" >&2; exit 1; }
done
python3 -c 'import tomllib; import hashlib; assert hasattr(hashlib, "file_digest")'
xcodebuild -version
revision="$(git rev-parse --verify HEAD)"
mkdir -p "$ROOT/build"
out="$(mktemp -d "$ROOT/build/personal-XXXXXXXX")"
checkout="$out/checkout"
mkdir "$checkout"
echo "本機建置目錄：$out"
git archive --format=tar "$revision" | tar -xf - -C "$checkout"
cd "$checkout"
export GITHUB_SHA="$revision"
support="$checkout/BuildSupport"
python3 "$support/check-dependencies.py" --strict
audit="$out/spice-source-audit"
native="$out/spice-candidate-build"
baseline="$out/baseline-preview"
candidate="$out/candidate-native"
runtime="$out/runtime"
echo "1/5 建立強化版 spice-gtk"
python3 "$support/audit-spice-source.py" --output "$audit"
python3 "$support/spice-receive-candidate.py" --audit "$audit"
python3 "$support/test-spice-file-xfer-framing.py" --archive "$audit/spice-gtk-0.43.tar.xz"
python3 -m venv "$out/venv"
"$out/venv/bin/python" -m pip install 'pyparsing==3.3.3' 'meson==1.12.1' 'jsonschema==4.25.1'
export PATH="$out/venv/bin:$PATH"
python3 "$support/build-spice-candidate.py" --audit "$audit" --work "$native"
mkdir "$candidate"
cp "$native/prefix/lib/libspice-client-glib-2.0.8.dylib" \
   "$audit/native-build-report.json" "$audit/spice-gtk-candidate-source-evidence.zip" "$candidate/"
echo "2/5 建置本機 Release App"
"$support/bootstrap-cocoaspice.sh"
"$support/generate-xcconfig.sh"
python3 "$support/cocoaspice/check_gpu_lifetime.py" ThirdParty/CocoaSpice
xcodebuild -project MacRemoteViewer.xcodeproj -scheme MacRemoteViewer -configuration Release \
    -destination 'platform=macOS,arch=arm64' ARCHS=arm64 ONLY_ACTIVE_ARCH=YES \
    -derivedDataPath "$out/release" CODE_SIGNING_ALLOWED=NO build
python3 "$support/package-portable.py" --app "$out/release/Build/Products/Release/Mac Remote Viewer.app" --guest-source-commit "$revision"
mkdir "$baseline"
cp dist/*.dmg dist/*.dmg.sha256 dist/*.bom.json dist/*.bom.json.sha256 "$baseline/"
echo "3/5 整合強化版 spice-gtk 並核對簽署與相依性"
python3 "$support/stage-spice-candidate-app.py" --baseline "$baseline" --candidate "$candidate" --output "$runtime"
app="$runtime/mounted-copy/Mac Remote Viewer.app"
set -- "$runtime"/candidate-package/*.bom.json
[[ $# -eq 1 && -f "$1" ]]
bom="$1"
set -- "$runtime"/candidate-package/*.dmg
[[ $# -eq 1 && -f "$1" ]]
image="$1"
graph="$runtime/ffmpeg-linkage-evidence.json"
python3 "$support/ffmpeg-linkage-evidence.py" --app "$app" --bom "$bom" --output "$graph"
echo "4/5 建立精簡版 DMG"
python3 "$support/ffmpeg-no-libav-experiment.py" --app "$app" --bom "$bom" --linkage "$graph" --output "$runtime/no-libav-experiment"
python3 "$support/ffmpeg-closure-experiment.py" --app "$app" --bom "$bom" --linkage "$graph" \
    --original-report "$runtime/no-libav-experiment/no-libav-evidence.json" --output "$runtime/closure-experiment"
python3 "$support/package-pruned-candidate.py" --original-app "$app" \
    --pruned-app "$runtime/closure-experiment/Mac Remote Viewer.app" --original-bom "$bom" \
    --original-dmg "$image" --linkage "$graph" --closure-report "$runtime/closure-experiment/closure-evidence.json" \
    --output "$runtime/pruned-dmg"
echo "5/5 驗證精簡版 DMG 與本機 TLS"
final="$runtime/pruned-dmg"
python3 "$support/validate-sbom.py" "$final"/package/*.bom.json --app "$final/mounted-copy/Mac Remote Viewer.app"
python3 "$support/test-loopback-tls.py" --app "$final/mounted-copy/Mac Remote Viewer.app"
mkdir "$out/install"
cp "$final"/package/*.dmg "$final"/package/*.dmg.sha256 "$final"/package/*.bom.json "$final"/package/*.bom.json.sha256 "$out/install/"
cp "$final/pruned-package-evidence.json" "$out/install/"
printf '%s\n' "$revision" > "$out/install/source-commit.txt"
echo "MRV_PERSONAL_BUILD_OK"
echo "本機測試安裝檔：$out/install/"
echo "僅自用；未公證，未上傳，未安裝至 Applications。"
