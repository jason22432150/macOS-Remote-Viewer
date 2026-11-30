# Alpha 第三方散布審查紀錄：第一輪

基準：Commit 7ad73baff153baf52376393f11c7b29cf6361245；CI #46459438679；runtime artifact 15400895155，baseline artifact 15397678231。已檢查實際 pruned inventory、安裝 Formula、notice archive 與固定雜湊的 upstream archive。精簡 DMG 16,028,459 bytes、59 個 signed Mach-O、27 個審查群組（24 個 Homebrew、App、CocoaSpice、修改版 spice-gtk）。DMG SHA-256 9a059afdd20fa39a93cd94f36d8f8c1f9d40ab4c3a1e72cbf9982d2ea529e8b6；SBOM SHA-256 e0e450586f8784c6441ed7cc19ec6c05ede4315687bd14f2d5b03e194bb5a75c。只適用此建置，不得套用至不同版本或雜湊。所有 24 個保留 Homebrew 元件均有來源候選與 notice 候選，並不等同完整對應原始碼。release_ready=false。

## 保留元件授權宣告（Formula 證據，非最終結論）

| 元件 | Formula 授權宣告 | 待審 |
|---|---|---|
| gettext 1.0 | GPL-3.0-or-later AND LGPL-2.1-or-later | 實際僅 libintl.8.dylib；runtime/intl COPYING.LIB 補入 notices；核對該庫原始碼與建置 |
| glib 2.90.1 | LGPL-2.1-or-later | 多種來源授權文字；歷史 Patch 與實際 build prefix |
| gstreamer 1.28.9 | LGPL-2.0-or-later AND LGPL-2.1-or-later AND MIT | GPL 選項開啟；逐保留 plugin、靜態相依與 Rust 資源核對 |
| jpeg-turbo 3.2.1 | IJG AND Zlib AND BSD-3-Clause | LICENSE.md、README.ijg、實際保留 libjpeg 來源；不得忽略其他內嵌碼 |
| json-glib 1.10.8 | LGPL-2.1-or-later | 對應來源與連結義務 |
| libnghttp2 1.71.0 | MIT | 保留著作權及授權文字 |
| libpsl 0.23.3 | MIT | 同上及 public suffix 資料來源 |
| libsoup 3.8.1 | LGPL-2.0-or-later | 對應來源與連結義務 |
| libusb 1.0.30 | LGPL-2.1-or-later | 同上 |
| libvpx 1.17.0 | BSD-3-Clause | Inline Patch、著作權及專利相關文件 |
| libx11 1.8.14 | MIT | 核對來源中完整 notices |
| libxau 1.0.12 | MIT | 同上 |
| libxcb 1.17.0 | MIT | 同上及生成碼 |
| libxdmcp 1.1.5 | MIT | 核對來源中完整 notices |
| lz4 1.11.1 | BSD-2-Clause | 核對實際函式庫來源 |
| openssl@4 4.1.0 | Apache-2.0 | 著作權、適用 NOTICE、修改及 provider |
| opus 1.6.1 | BSD-3-Clause | 著作權及專利相關文件 |
| orc 0.4.44 | BSD-2-Clause AND BSD-3-Clause | COPYING 含多項授權 |
| pcre2 10.49 | BSD-3-Clause | 完整 notices |
| phodav 3.2 | LGPL-2.1-only | 核對連結及相應 LGPL 條件；不能改寫為 or-later |
| pixman 0.46.4 | MIT | 完整 notices |
| sqlite 3.54.1 | blessing | 非 SPDX 授權識別碼；保存 sqlite3.c 原始聲明，區分 autosetup/TEA 工具授權 |
| usbredir 0.15.0 | GPL-2.0-or-later AND LGPL-2.0-or-later | 實際保留 libusbredirhost/parser；COPYING、COPYING.LIB 與個別來源核對 |
| zstd 1.5.7_1 | (BSD-3-Clause OR GPL-2.0-only) AND BSD-2-Clause AND MIT | 實際保留 libzstd；核對 BSD 選項適用範圍、其他來源；不得將 GPL-2.0-only 認定為 GPLv3 相容 |

AND/OR 只重述 Formula 的 all_of/any_of 結構，不是對已簽署二進位的 SPDX 授權結論。以上各列皆待完成相應來源、授權文本及建置輸入審查。另有 CocoaSpice Apache-2.0 overlay、修改版 spice-gtk 與 GPL-3.0-only App，須保存其完整來源、修改通知與適用授權。

## 實際缺漏與下一步

- gettext：安裝 notices 只有 AUTHORS、COPYING（GPLv3）；已在固定上游 tar 確認 gettext-runtime/COPYING 與 gettext-runtime/intl/COPYING.LIB（LGPLv2.1），應保存後者，不能只靠根目錄 GPL。
- GStreamer：實際保留 27 個 Mach-O（含 scanner、原生 plugins 與核心）；安裝 Formula 有 -Dgpl=enabled、-Drs=enabled、-Dlibav=enabled。雖裁減 libgstlibav 和 FFmpeg dylib，不能推定剩餘二進位的授權或無 Rust/靜態相依。上游 monorepo 和 rs 資源已取得；補各保留 subproject 的 COPYING、檢視 build inputs。
- GLib：歷史 Formula 兩個 revision 均匹配去除 bottle metadata 的安裝 Formula；Patch 已重播三個上游檔案，但 prefix placeholder 尚未替換、receipt tap_git_head=null，未證明 bottle 實際建置來源。
- SQLite：安裝 notices 只有 autosetup/TEA 等來源候選；實際應保存 sqlite3.c 檔首聲明，並保留原始 amalgamation 封存。
- LAME 仍有下載缺漏，但已不在精簡 signed-file 清單，不應當作保留元件的來源缺漏；是否含其他相關程式碼仍須確認。
- 下一輪以這些具體缺漏為優先，不重複擴大企業級稽核。尚未完成真實 PVE 測試，禁止公開上傳候選 DMG。此文件不構成法律批准。
