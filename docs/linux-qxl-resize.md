# Linux QXL / X11：遠端解析度未套用

如果 Viewer 顯示「遠端未套用」，先分清楚兩件事：**Guest 有沒有收到首選模式**，以及 **桌面有沒有套用它**。已在 Kali Xfce/X11 的單一 QXL 顯示上確認：Viewer 請求 1280×800、1280×720 後，Linux QXL 分別發出 hotplug，`xrandr` 已列出新的首選尺寸，但實際顯示尺寸沒有變。手動選首選模式後，Viewer 就回報了新尺寸。不是所有 Guest 都是這個原因。

## 先確認，再手動套用

在 **Linux Guest 裡的桌面終端機** 執行，而不是 Mac、Proxmox 主機或 SSH：

```sh
printf '%s\n' "$XDG_SESSION_TYPE"
xrandr --query
```

找出目前啟用的輸出。模式行旁的 `*` 是目前正在使用的模式，`+` 是首選模式。一個解析度可能有多個首選更新率，並不代表有多個尺寸。只有當目標尺寸已列出並標示為首選，才有必要嘗試這個方法；例如輸出是 `Virtual-1` 時：

```sh
xrandr --output Virtual-1 --preferred
```

將 `Virtual-1` 換成你實際看到的輸出名稱。此命令只選擇該輸出所公布的首選模式，不建立新模式或改驅動。如果 Guest 沒有公布目標尺寸，先用桌面「顯示」挑一個已支援的模式，或在 Viewer 用本機縮放。單純重複請求相同尺寸不能替桌面套用模式。

## 可選：只在本次工作階段自動跟隨

這個工具是獨立腳本，不在 Mac App 或 MCP 裡執行。從你正在審查的 GitHub 版本取得 [`GuestTools/qxl_preferred.py`](../GuestTools/qxl_preferred.py)，先看過內容，再把檔案放到 **Linux Guest**。不要用 `curl | sh`。要求：

- Python 3.8+ 和該發行版的 `/usr/bin/xrandr`（Kali／Debian 屬於 `x11-xserver-utils`）。
- 同一個已登入的 X11 桌面使用者，**不要用 sudo**。只能有一個連接且啟用的 QXL Virtual 顯示器。
- 不支援 Wayland、SSH/遠端 X11、Windows、其他顯示卡、多螢幕、旋轉/縮放輸出。**不會修改 Windows 或 Windows 驅動**。

在放置腳本的 Guest 目錄：

```sh
python3 qxl_preferred.py --check
python3 qxl_preferred.py --watch
```

1. `--check` 只印出現有與首選尺寸，不改設定。沒有合格的首選尺寸時會顯示不可用。
2. `--watch` 啟動時也不會先套用已有的首選模式。留著終端機開啟，在 Viewer 換到另一個已支援的固定尺寸，例如 1280×800，再試 1280×720。工具會等待新尺寸穩定後才嘗試一次。它只選用該輸出正式列出的首選模式，並回讀解析度、更新率與 XRandR 模式 ID 確認成功。就算前一個模式暫時不在可選清單裡，也只有在 XRandR 仍可信地回報為現用模式時才會繼續。允許範圍為 320×200 至 4096×2160，並且目標必須已由 Guest 公布。
3. 若你在 Guest 手動改解析度或更新率，工具觀察到不同的活動模式就會停止；錯誤、不確定或輸出變更也會停止，不重試。讀取與套用不具原子性，如要手動調整，請先按 **Ctrl+C** 停止，再用「顯示」設定。你可以重新執行 `--watch`，以當時現況開始跟隨下一個新首選模式。
4. 停止請按 **Ctrl+C**，不會回復之前的模式。要移除，刪除你複製的腳本即可。它不安裝服務、不開網路連接、不寫設定、不變更 PVE，不會在重登或重開機後自動執行。

[SPICE 顯示流程](https://www.spice-space.org/multiple-monitors.html) · [XRandR 手冊](https://manpages.debian.org/trixie/x11-xserver-utils/xrandr.1.en.html)

測試有比對模擬的模式變更、手動覆寫與錯誤拒絕。上面 Kali 的結果來自手動 XRandR 驗證，不代表此工具已在該 VM 實跑。
