# v0.1.0-alpha.1 發布準備

狀態：待審查，非正式發布。目標 Apple Silicon ARM64，ad-hoc 簽章，未經 Apple 公證。維護者原創程式碼 GPL-3.0-only；第三方保留各自條款。發布時以最終同一 Commit、DMG、SBOM 與完整對應來源證據為準。

## 最新已驗證基線

Commit `2394eb1484e0e08fc0ed5c811e80a81962428524`；CI #46446468145；pruned runtime evidence artifact 15396508255。精簡 DMG 15,718,857 bytes、59 個 signed Mach-O。以下清單由該次實際精簡 SBOM 得出，並非授權結論。

| 保留 Homebrew formula | 版本 |
|---|---|
| gettext | 1.0 |
| glib | 2.90.1 |
| gstreamer | 1.28.9 |
| jpeg-turbo | 3.2.1 |
| json-glib | 1.10.8 |
| libnghttp2 | 1.71.0 |
| libpsl | 0.23.3 |
| libsoup | 3.8.1 |
| libusb | 1.0.30 |
| libvpx | 1.17.0 |
| libx11 | 1.8.14 |
| libxau | 1.0.12 |
| libxcb | 1.17.0 |
| libxdmcp | 1.1.5 |
| lz4 | 1.11.1 |
| openssl@4 | 4.1.0 |
| opus | 1.6.1 |
| orc | 0.4.44 |
| pcre2 | 10.49 |
| phodav | 3.2 |
| pixman | 0.46.4 |
| sqlite | 3.54.1 |
| usbredir | 0.15.0 |
| zstd | 1.5.7_1 |

另含 App、CocoaSpice overlay 與修改版 spice-gtk 0.43。已從 signed-file 清單移除 dav1d、ffmpeg、lame、libvmaf、mpg123、svt-av1、x264、x265、xz；移除檔案不證明無靜態程式碼或其他來源義務。

## 發布必要條件

- [x] 維護者選擇原創程式碼 GPL-3.0-only，加入完整 LICENSE 與 README 授權聲明。
- [ ] CI 重新建置、掛載精簡版 DMG，驗證 LICENSE、SHA-256、SBOM、簽章及 runtime。
- [ ] 取得同一建置的 pruned-distribution-inventory 與其繼承來源證據，逐元件核對授權文字、著作權、複合選項、來源及修改通知。Apache-2.0 與 GPLv3 相容不等同自動完成 Apache 通知義務。
- [ ] 補齊 GLib 歷史 Patch／實際 bottle 建置輸入、CocoaSpice 靜態相依及修改通知，以及其他保留元件的完整對應原始碼與建置／安裝腳本；對移除元件確認無殘留依賴及適用義務。
- [ ] 確認專案程式碼著作權與第三方來源權限。依 GPLv3 第 6 節提供機器可讀完整對應原始碼，不能僅依賴未固定的上游連結或 SBOM。
- [ ] 實機驗收：Debian Command+V/C 不再卡鍵、VV 開檔前景、狀態列與分頁、真實 PVE Windows/Linux、複製貼上及斷線復原。
- [ ] 設計並驗證精簡版 promotion 與同一 Commit 的來源、授權、DMG 校驗閘門；現有 Draft Release fail-closed 不得繞過。
- [ ] 完成審查後，由維護者核對草稿並公開 prerelease，包含精簡 DMG、校驗檔、SBOM、完整 notices、對應來源及建置說明。

## 審查參考

- GPLv3 全文：https://www.gnu.org/licenses/gpl-3.0.en.html
- GNU GPL FAQ：https://www.gnu.org/licenses/gpl-faq.html
- Apache-2.0 / GPLv3 相容性：https://apache.org/licenses/GPL-compatibility.html

CI 中 `[distribution-review]` 提交標記僅觸發額外來源證據和審查清單，不解除發布閘門，也不公開上傳精簡版 DMG。此清單不是法律批准。


## 最新審查結果

CI #46459438679 全四項工作通過，GPL LICENSE 已包含在掛載驗證中。新精簡 DMG 16,028,459 bytes、59 個 signed Mach-O、27 個待審群組；24 個保留 Homebrew 元件均取得來源及 notice 候選，LAME 缺漏不在精簡清單內。已完成第一輪 Formula 授權宣告人工比對（含六個複合宣告）與來源/notice 缺漏識別，詳見 [第一輪第三方審查](alpha-third-party-review.md)。不等同完整對應來源或散布批准。
