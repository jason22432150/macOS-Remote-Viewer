# Third-Party Notices

本 App 連結或參考下列第三方元件。散布前必須依各授權補齊完整 notices 與來源對應。

| 元件 | 用途 | 授權（待發布時再核對鎖定版本） |
|---|---|---|
| CocoaSpice | SPICE Cocoa bindings 與 Metal renderer | Apache-2.0 |
| spice-gtk / libspice-client-glib-2.0 | SPICE channel、proxy、TLS、agent | LGPL-2.1-or-later 等（見 spice-gtk 發行說明） |
| GLib / GObject / GIO | 事件迴圈與物件系統 | LGPL-2.1-or-later |
| GStreamer | CocoaSpice 連結依賴；第一版關閉音訊 | LGPL-2.1-or-later |

CocoaSpice 與底層 C 程式庫授權不同，不可只複製一份 NOTICE 就視為完成。

## 發布前必須核對

上游來源：
- CocoaSpice: https://github.com/utmapp/CocoaSpice
- spice-gtk: https://gitlab.freedesktop.org/spice/spice-gtk
- GLib: https://gitlab.gnome.org/GNOME/glib
- GStreamer: https://gitlab.freedesktop.org/gstreamer/gstreamer
- Homebrew formula: https://github.com/Homebrew/homebrew-core

打包還包含傳遞 dylib、plugins、scanner 及可能的 OpenSSL provider。須依實際二進位對應 formula / 版本逐一確認授權、保存完整授權文字及適用來源取得方式，並核對 CocoaSpice overlay 修改通知義務。專案自身授權由著作權人決定。CI 通過不代表完成散布義務。

## 缺少 keg 授權聲明時的補取

CI #45596255639（2026-11-25）34 個觀察到的 Homebrew keg，OSV 無命中，31 個已有候選聲明；缺 GLib 2.90.1、JSON-GLib 1.10.8、SQLite 3.54.1。GNOME 官方文件標示 GLib 與 JSON-GLib 為 LGPL-2.1-or-later；SQLite 核心為公有領域（https://www.sqlite.org/copyright.html），其原始碼開頭宣告可作候選資料，不應捏造傳統 LICENSE。新版工具僅對上述三個缺漏 keg 以相同穩定版本與 Homebrew revision 核對 formula、HTTPS 官方主機及 SHA-256 後讀取來源封存檔中的候選聲明／SQLite 原始碼前 4096 bytes，保存來源 metadata；不解壓至檔案系統、不安裝或更新套件。取得失敗仍明列 missing-review-required。此來源比對不等於證明瓶裝二進位的完整對應原始碼或補齊下游 patches、所有授權義務；尚須人員審查 LGPL/GPL 等散布條件、專案自身授權及完整 notices。


## Candidate 散布證據清單

CI 會從實際 Candidate SBOM、baseline audit/notices、修改版 source evidence、staging report 與建置紀錄產生 distribution-inventory.json。每個 signed Mach-O 檔案歸入唯一元件群組，並記錄 signed SHA-256、已收集授權候選文件與來源證據。CocoaSpice overlay、靜態連結與其他未觀察依賴明列待審。所有授權結論保持空值，release_ready 固定為 false；此清單不是完整授權清單或法律批准，不得用來宣稱可散布。


Installed Homebrew formula/receipt 與 FFmpeg dylib 自身回報的 configuration/license 將封存至 homebrew-recipe-evidence.zip；與 baseline SBOM 及 native manifest 綁定，Candidate 清單只採用仍實際散布的 keg。這些是建置與授權線索，並非 SPDX 結論，也不代表已取得完整上游原始碼、資源、下游 patch 或靜態依賴證據。


CocoaSpice 修改版來源證據將保存在 cocoaspice-source-evidence.zip：鎖定上游 Git archive、修改後完整 regular files、兩個上游 Symbolic Link 目標資料、overlay diff、建置配方及原始 LICENSE。保留授權文件並不等於完成 Apache-2.0 修改聲明、NOTICE（若適用）及所有靜態相依審查；發布閘門仍保持關閉。


Homebrew 上游來源候選封存 `homebrew-upstream-evidence.zip` 以實際安裝 Formula 的固定 URL/SHA-256 為依據，優先收集 FFmpeg、GLib、GStreamer、JSON-GLib、x264、x265、SQLite。未取得、動態 Ruby、Git revision、inline patch、平台條件與其他資源均仍需審查；候選來源不代表完整對應原始碼，literal license 也不等同 SPDX 結論。


CI #46134781269 的實際 FFmpeg 六個 dylib 均回報 `GPL version 3 or later`，configuration 包含 `--enable-gpl` 及 `--enable-version3`。不得將目前 FFmpeg bottle 認定為 LGPL；需審查整體連結與散布條件或評估不含 GPL 的替代建置。SQLite literal version 與其他 formula mirror 宣告增加解析支援；x264 固定 Git revision 尚待來源收集。仍不得宣告完整對應原始碼或合法散布。


x264 固定 Git revision 證據另存 `homebrew-git-source-evidence.zip`，以封存的實際 Formula、原始 commit object 與 Git tree hash 驗證來源，不執行原始碼或解壓。下載不可用時明列狀態；不代表已完成授權審查或完整對應原始碼。


CI #46143648742 確認 x264 Git 來源已取得並驗證 Commit／Tree，七個優先元件皆有來源證據。固定 URL/SHA-256 收集現擴展至所有實際觀測的 baseline Homebrew keg；新增非優先來源的未允許 redirect 會阻擋且明列缺漏，原優先來源仍直接失敗。仍需補齊動態配方、inline patch、建置資源及逐元件授權審查。


來源收集新增固定 GNU Formula mirror／特定 LAME SourceForge master 備援，仍須匹配原 SHA-256。`homebrew-inline-patch-evidence.zip` 保存實際 Formula `patch :DATA` 的原始位元組並與來源證據綁定；不代表已套用或完成所有下游修改、資源及法律審查。


已驗證 Inline Patch 三個元件及 gettext 來源；LAME 仍未取得，新增限定路徑的官方 SourceForge 鏡像及 spice-gtk 固定 pyparsing 資源來源。GLib 本地 tap Patch 缺少安裝時 tap Git revision，保留未驗證狀態；來源範圍提示不構成完整 Ruby 解析或授權結論。


Candidate `distribution-inventory.json` 新增 `review_queue`，逐元件列出來源、授權、Patch、連結及散布待審事項。專案根目錄尚未發現 LICENSE/COPYING 候選檔；未替著作權人選擇授權。FFmpeg 實際 GPL 回報、LAME 缺少來源、GLib 本地 Tap Patch 缺少可核實版本均不得自動批准。


新增 `ffmpeg-linkage-evidence.json`（Candidate ARM64 實際 signed Mach-O load command 及傳遞相依證據），供 GPL/LGPL 替代建置評估使用。不等同實際 GStreamer codec 執行路徑或授權結論；不移除或替換現有二進位檔。


FFmpeg 連結 CI 已確認 `libgstlibav.dylib` 為唯一直接外部 consumer。新增隔離式 no-libav 測試副本，僅移除該 plugin 與六個 FFmpeg dylib，比對 decoder factory 與啟動/TLS；不代表完整解碼功能或 GPL-free/LGPL 授權，仍保留其他元件。正式 Candidate 不變。


新增隔離式 FFmpeg closure 裁減實驗：只在已驗證 signed graph、明確八元件 allowlist 與無保留連結的條件下移除 15 個 Mach-O（含原先七個）。候選副本非正式套件，尚未證實所有執行期動態載入、授權或散布合規；原始 Candidate 與審查清單不變。


精簡測試 DMG 使用獨立 CycloneDX SBOM，僅移除實際已裁減的檔案與空元件群組，保留修改版 spice-gtk 及其餘元件來源資訊。NOTICE 仍保守保留原始資訊，不代表剩餘元件已完成授權審查；僅 CI 驗證，禁止正式散布。


維護者已選擇原創程式碼 GPL-3.0-only，完整條款見根目錄 LICENSE。第三方元件原授權不變；不得將 Apache/LGPL 等第三方程式碼的既有著作權及授權聲明移除。精簡版 2394eb1 的實際 SBOM 已確認移除 FFmpeg、LAME 等九個 signed-file 群組，仍需逐一審查保留元件及靜態相依，不能以原創程式碼的 GPL 決策代替散布審查。


最新 GPL-3.0 版精簡包 CI #46459438679 通過。實際保留 24 個 Homebrew 元件皆有來源及 notice 候選；六個複合 Formula 宣告已逐項核對，見 docs/alpha-third-party-review.md。gettext libintl 的 LGPL 文字、GStreamer 保留子專案及靜態相依、SQLite amalgamation 聲明、GLib prefix 替換仍待補齊。所有結論維持待審。
