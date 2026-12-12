# ai-autocad-toolkit

**AI cho AutoCAD: MCP + LLM + LISP.** Gõ `AI` ngay trong AutoCAD, nói bằng tiếng Việt, và Claude tự viết LISP, vẽ, nhờ bạn click điểm khi cần, rồi chụp màn hình để tự soát. Kit cũng có cổng kiểm tra LISP do AI viết, công cụ soát tiêu chuẩn CAD cho bản vẽ từ mọi nguồn (KetcauSoft, người vẽ, AI), và bộ sinh bản vẽ mặt bằng từ JSON.

<img src="docs/images/nha_pho_5x12.png" alt="Bản vẽ mặt bằng nhà phố 5x12m do kit sinh ra" width="320" align="right">

> Trạng thái: **0.2.1, thử nghiệm.** Agent của ứng dụng chat bật prompt caching (giảm chi phí mỗi lần vẽ). Có ứng dụng chat Windows (`AI-AutoCAD.exe`, bản cài không cần Python). Bộ eval 24 tác vụ (Claude thật trên AutoCAD 2027, k=3: pass^3 96%; agent nhúng của ứng dụng chạy lời giải tham chiếu trên AutoCAD 2027 thật: 24/24). Đã kiểm thử: Linux (157/157, AutoCAD giả lập, gồm MCP qua HTTP có token); Windows 11 + AutoCAD COM giả lập (19/19); **Windows 11 + AutoCAD 2027 thật (20/20 + duyệt/hoàn tác 6/6, ứng dụng đã cài: vẽ, duyệt, hoàn tác, lịch sử, Trusted Locations, `--mcp`)**; **Windows 11 + ZWCAD 2026 thật (20/20 + 6/6)**. Hãy thử trên bản sao bản vẽ trước.

---

## Cài đặt

Cần Python 3.10 trở lên và git.

```bash
pip install "ai-autocad-toolkit[all] @ git+https://github.com/NMinh-123/ai-autocad-toolkit.git"
```

- `[all]` = `[agent]` (Claude API cho lệnh `AI` trong AutoCAD), `[windows]` (pywin32, pillow, pyautogui để điều khiển AutoCAD) và `[app]` (ứng dụng chat: pywebview, keyring).
- Chỉ cần công cụ kiểm tra/sinh bản vẽ, không điều khiển AutoCAD:
  ```bash
  pip install "git+https://github.com/NMinh-123/ai-autocad-toolkit.git"
  ```
- Hoặc dùng [pipx](https://pipx.pypa.io/) / [uv](https://docs.astral.sh/uv/) để cài thành công cụ riêng:
  ```bash
  pipx install "ai-autocad-toolkit[all] @ git+https://github.com/NMinh-123/ai-autocad-toolkit.git"
  ```
  ```bash
  uv tool install "ai-autocad-toolkit[all] @ git+https://github.com/NMinh-123/ai-autocad-toolkit.git"
  ```

Kiểm tra cài đặt:
```bash
ai-autocad --version
```

Cập nhật lên bản mới nhất:
```bash
pip install --upgrade --force-reinstall "ai-autocad-toolkit[all] @ git+https://github.com/NMinh-123/ai-autocad-toolkit.git"
```

---

## Bắt đầu nhanh

### 1. Nhúng AI vào AutoCAD (Windows + AutoCAD bản đầy đủ 2021 trở lên)

```bash
ai-autocad setup
```

Lệnh này tạo `~/ai_cad/ai_std.lsp`, `~/ai_cad/ai_bridge.lsp` và thư mục `jobs`, rồi in hướng dẫn. Trong AutoCAD:
1. `APPLOAD` → **Startup Suite** → thêm hai file `.lsp` vừa tạo.
2. `OPTIONS` → Files → **Trusted Locations** → thêm thư mục `jobs`.

Sau đó khai báo thư mục job và API key (mở terminal mới sau khi chạy `setx`):
```bash
setx AI_CAD_JOBS "%USERPROFILE%\ai_cad\jobs"
```
```bash
setx ANTHROPIC_API_KEY sk-ant-...
```

Chạy agent và để cửa sổ này mở:
```bash
ai-autocad-agent
```

Trong AutoCAD gõ `AI`, ví dụ: *"Vẽ mặt cắt dầm 220x400 tỉ lệ 1/25 tại điểm tôi chọn"*.

### 1b. Ứng dụng chat trên Windows

Cửa sổ chat riêng nằm cạnh AutoCAD: gõ yêu cầu, xem từng bước AI làm (đọc bản vẽ, chạy LISP, kết quả từng bước), AI vẽ
thẳng vào bản vẽ đang mở. Dùng chung agent, cổng kiểm tra LISP và cảnh báo injection với lệnh `AI`.

**Cài bản đóng gói (không cần Python):** chạy `AI-AutoCAD-<phiên bản>-setup.exe` (trình cài đặt, cài theo người dùng,
không cần admin, gỡ trong Settings > Apps). Hoặc dùng bản zip: tải `AI-AutoCAD-<phiên bản>-win64.zip`, giải nén, rồi chạy:
```bash
powershell -ExecutionPolicy Bypass -File install.ps1
```
Ứng dụng được cài vào `%LOCALAPPDATA%\Programs\AI-AutoCAD` (không cần quyền admin), có lối tắt Start Menu (`-Desktop`
để thêm lối tắt Desktop), gỡ trong Settings > Apps. Hoặc chạy thẳng `AI-AutoCAD\AI-AutoCAD.exe` trong thư mục giải
nén. Máy cần WebView2 Runtime (có sẵn trên Windows 10/11 cập nhật). Exe chưa ký số nên SmartScreen cảnh báo khi chạy lần
đầu (More info > Run anyway).

**Cài bằng winget** (khi gói `NMinh-123.AIAutoCAD` đã được duyệt vào kho winget của Microsoft):
```bash
winget install NMinh-123.AIAutoCAD
```
Exe chưa ký số nên Microsoft Defender SmartScreen có thể chặn bộ cài khi cài qua winget: chọn **More info > Run
anyway**, hoặc dùng `setup.exe` tải từ trang Releases. Manifest nằm trong `packaging/winget/`.

**Hoặc cài bằng pip:**
```bash
pip install "ai-autocad-toolkit[app] @ git+https://github.com/NMinh-123/ai-autocad-toolkit.git"
```
```bash
ai-autocad-app
```

Tính năng:
- **Khoá API của bạn (BYOK)**, nhập trong ⚙, tạo tại console.anthropic.com. Khoá chỉ nằm trong bộ nhớ, hoặc trong
  Windows Credential Manager nếu chọn "Nhớ khoá". Không ghi ra file hay log.
- **Dùng gói Claude Pro/Max:** gói không dùng được trong ứng dụng bên thứ ba, nên ⚙ có nút "Thêm vào Claude Desktop"
  (ghi MCP server `AI-AutoCAD.exe --mcp` vào cấu hình Claude Desktop, sao lưu file cũ) và lệnh `claude mcp add` cho
  Claude Code. Khi đó Claude Desktop/Code (đăng nhập bằng gói của bạn) điều khiển CAD.
- **Thẻ duyệt ngay trong chat** cho thao tác rủi ro (xoá, purge, lưu file...): mặc định chọn Từ chối, hết 10 phút không
  trả lời cũng là từ chối, bấm Dừng khi đang chờ cũng là từ chối.
- **Nút ↶** hoàn tác bước vẽ/sửa cuối của AI (một job LISP = một bước Undo), từ chối nếu bạn đã vẽ thêm sau đó.
- **Banner cảnh báo** khi bản vẽ chứa chữ trông như lời dặn nhắm vào AI (handle, layer, nguyên văn).
- **Lịch sử** (☰) lưu trong `%LOCALAPPDATA%\ai-autocad\history.sqlite`; mở lại hội thoại cũ và chat tiếp với đủ ngữ
  cảnh.
- **Chi phí ước tính** theo bảng giá API và **trần chi phí mỗi hội thoại** (mặc định $2; chạm trần thì AI dừng). Chọn
  model trong ⚙.
- **Trusted Locations:** nếu AutoCAD chưa tin cậy thư mục job (`~/ai_cad/jobs`), ứng dụng hiện nút thêm vào
  `TRUSTEDPATHS` (hỏi trước khi ghi).
- Chọn CAD đang mở (AutoCAD, ZWCAD, GstarCAD, BricsCAD qua COM; AutoCAD LT chưa hỗ trợ). Mọi thao tác CAD chạy trên một
  luồng riêng nên cửa sổ không đơ khi AutoCAD bận; nút Dừng dừng sau bước đang chạy.
- Báo khi có phiên bản mới trên GitHub Releases (chỉ đọc API release công khai, không tự tải; tắt được trong ⚙).
- `--demo`: kịch bản mẫu không gọi Claude (vẽ khung 3000x2000; tin nhắn có chữ "xoá" thì thử thẻ duyệt), để kiểm tra
  kết nối CAD trước khi nhập khoá.
- Lỗi khởi động của bản đóng gói được ghi vào `%LOCALAPPDATA%\ai-autocad\app-crash.log` và báo bằng hộp thoại.

**Build bản đóng gói** (trên Windows, tại gốc repo):
```bash
powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
```
Kết quả: `dist\AI-AutoCAD\AI-AutoCAD.exe` và `dist\AI-AutoCAD-<phiên bản>-win64.zip` (khoảng 49 MB, kèm
`install.ps1`/`uninstall.ps1`). Máy build có Inno Setup 6 (đã thử với 6.7.4) thì script tạo thêm
`AI-AutoCAD-<phiên bản>-setup.exe` (khoảng 40 MB) từ `packaging/windows/AI-AutoCAD.iss`.

### 2. Dùng với Claude Desktop / Claude Code (MCP)

In ra cấu hình MCP (đường dẫn Python được điền sẵn), rồi dán vào `claude_desktop_config.json`:
```bash
ai-autocad mcp-config
```

Hoặc in lệnh `claude mcp add` cho Claude Code:
```bash
ai-autocad mcp-config --claude-code
```

Không có AutoCAD hoặc đang ở Linux/macOS: thêm `--fake` để dùng AutoCAD giả lập.

### 2b. Claude Code (gói claude.ai) điều khiển CAD ở máy khác qua HTTP

Dùng khi CAD chạy trên máy Windows khác hoặc trong VM, còn Claude Code chạy ở máy của bạn bằng gói Pro/Max (không cần API key).

1. Trên máy Windows, tạo token (in ra MỘT lần, kèm lệnh `claude mcp add` cho máy client):
   ```bash
   ai-autocad token create --name laptop
   ```
2. Vẫn trên máy Windows, chạy trong **phiên desktop** (không qua SSH/dịch vụ):
   ```bash
   ai-autocad-mcp --transport streamable-http --host 0.0.0.0 --port 8765 --allowed-host <IP-máy-Windows>:8765
   ```
3. Trên máy chạy Claude Code:
   ```bash
   claude mcp add --transport http ai-autocad http://<IP-máy-Windows>:8765/mcp --header "Authorization: Bearer <token>"
   ```

> 🔐 HTTP **bắt buộc bearer token** (server không khởi động nếu chưa có token; `--no-auth` chỉ cho `--host 127.0.0.1`). Scope: `cad:read` (đọc, công cụ offline), `cad:exec` (vẽ/sửa, hoàn tác), `ui:control` (chuột/phím). Thu hồi: `ai-autocad token revoke laptop`. Vẫn nên giới hạn firewall cho đúng máy tin cậy.

Đã kiểm chứng: Claude Opus 5.5 (gói claude.ai) qua MCP HTTP tự vẽ mặt bằng 5 phòng, mặt cắt dầm có cốt thép và trục định vị trên AutoCAD 2027 thật, rồi tự đọc lại số đối tượng và chụp màn hình để kiểm tra.

### 3. Công cụ dòng lệnh (không cần AutoCAD)

```bash
ai-autocad example                                   # chép ví dụ ra ./ai_autocad_examples
ai-autocad draw --spec ai_autocad_examples/nha_pho_5x12.json --out out/nha_pho   # JSON → DXF + LISP + PNG
ai-autocad lint my_ai_code.lsp                       # soát LISP do AI viết
ai-autocad lint my_ai_code.lsp --harden safe.lsp     # thêm UNDO + *error* handler
ai-autocad check banve.dxf --scale 25 --fix          # soát tiêu chuẩn CAD + sinh LISP sửa layer
ai-autocad draw --prompt "Nhà phố 5x12m: khách, bếp, 2 ngủ, WC" --out out/nha   # cần ANTHROPIC_API_KEY
```

---

## MCP server: 18 tool

| Nhóm | Tool |
|---|---|
| Sinh bản vẽ (DSL) | `get_spec_schema`, `validate_spec`, `build_drawing`, `preview_drawing`, `inspect_dxf` |
| LISP do AI viết | `get_lisp_std`, `lint_lisp`, `harden_lisp` |
| Tiêu chuẩn CAD | `check_cad_standard`, `make_fix_lisp` |
| **Điều khiển AutoCAD đang mở** | `acad_status`, `acad_run_lisp`, `acad_undo_last`, `acad_get_vars`, `acad_list_entities` (`detail=true`: hình học để tự đo), `acad_pick_point`, `acad_screenshot`, `acad_draw_plan` |
| Chuột/phím thật (cho hộp thoại; chỉ khi `AI_CAD_ALLOW_UI=1`) | `acad_ui_click`, `acad_ui_type` (`escape_first`, `to_command_line` cho dòng lệnh nổi của AutoCAD 2026+) |

**An toàn:**
- Mọi LISP đều qua `lint_lisp` trước khi chạy: chặn hàm Common Lisp, hàm bịa, ghi/xoá file, `load`, `eval`, shell, registry, COM, VBA, NETLOAD, đổi SECURELOAD/TRUSTEDPATHS, tên lệnh dựng động.
- Lệnh rủi ro (ERASE, PURGE, QSAVE...) chỉ chạy khi **người dùng** đồng ý trong hộp thoại do server/agent bật lên (MCP elicitation, hoặc hộp thoại Windows với lệnh `AI`). Model không tự cho phép được; client không hỏi được người dùng thì bị từ chối.
- Mỗi lần chạy LISP là một bước UNDO; `acad_undo_last` hoàn tác đúng bước của AI và từ chối nếu người dùng đã sửa bản vẽ sau đó.
- `AI_CAD_LISP_APPROVAL=always`: Claude Code hỏi người dùng trước **mọi** lần chạy LISP, kể cả ở chế độ auto.

## Biến môi trường

| Biến | Ý nghĩa | Mặc định |
|---|---|---|
| `AI_CAD_BACKEND` | `com` (AutoCAD thật) / `fake` (giả lập) | `com` trên Windows, `fake` nơi khác |
| `AI_CAD_JOBS` | Thư mục job LISP (phải nằm trong Trusted Locations; SECURELOAD chặn nạp từ `%TEMP%`) | `~/ai_cad/jobs` (thư mục `ai-autocad setup` tạo) |
| `AI_CAD_OUT` | Thư mục đầu ra của MCP server | `~/ai_cad_out` |
| `AI_CAD_STANDARD` | File tiêu chuẩn CAD JSON của công ty | tiêu chuẩn mẫu đi kèm |
| `AI_CAD_ALLOW_UI` | `1` để cho AI dùng chuột/phím thật | tắt |
| `AI_CAD_PROGID` | ProgID COM của phần mềm CAD. Đã thử `ZWCAD.Application`; GstarCAD, BricsCAD... chưa thử | `AutoCAD.Application` (tự dò bản có số, vd `AutoCAD.Application.26` của AutoCAD 2027) |
| `AI_CAD_LISP_DIR` | Thư mục chứa `ai_std.lsp`/`ai_bridge.lsp` (job tự nạp vào bản vẽ chưa có) | `~/ai_cad` |
| `AI_CAD_MODEL` | Model Claude cho agent | `claude-opus-5-5` |
| `ANTHROPIC_API_KEY` | Khoá API cho `ai-autocad-agent` và `draw --prompt` | |
| `AI_CAD_TOKENS` | Kho bearer token của MCP qua HTTP (chỉ lưu SHA-256) | `~/ai_cad/mcp_tokens.json` |
| `AI_CAD_LISP_APPROVAL` | `always`: hỏi người dùng trước mọi lần `acad_run_lisp`; `risky`: chỉ thao tác rủi ro | `risky` |

## Tài liệu

- [docs/HUONG_DAN_NHUNG_AUTOCAD.md](docs/HUONG_DAN_NHUNG_AUTOCAD.md): kiến trúc nhúng AI, cài đặt Windows, lớp an toàn, những gì đã/chưa kiểm thử
- [docs/BAO_CAO_KET_HOP.md](docs/BAO_CAO_KET_HOP.md): kết hợp với KetcauSoft và LISP do AI viết
- [docs/BAO_CAO_AI_AutoCAD.md](docs/BAO_CAO_AI_AutoCAD.md): nghiên cứu ứng dụng AI vào AutoCAD ở các nước dẫn đầu về AI

## Cấu trúc mã

```
src/ai_autocad/
├── cli.py               lệnh ai-autocad
├── mcp_server.py        lệnh ai-autocad-mcp (MCP stdio/HTTP, cần mcp >= 2.3)
├── auth.py              bearer token + scope cho MCP qua HTTP
├── agent_service.py     lệnh ai-autocad-agent (nhận lệnh AI từ AutoCAD, vòng tool-use với Claude)
├── app/                 lệnh ai-autocad-app: core.py (phiên chat, luồng CAD, duyệt, khoá), store.py (cài đặt, lịch sử
│                        SQLite, bảng giá), integrations.py (Claude Desktop/Code, kiểm tra cập nhật), main.py
│                        (pywebview, --mcp), static/ (giao diện)
├── bridge/              điều khiển AutoCAD: com_backend (Windows), fake_backend (giả lập), live_tools
├── toolkit/             DSL, validator, DXF/LISP writer, lisp_gate (lint/harden), cad_standard
├── lisp/ai_bridge.lsp   phía AutoCAD: lệnh AI, AIRESET, trao đổi kết quả
├── standards/           tiêu chuẩn CAD mẫu (layer, màu, cỡ chữ, alias)
└── examples/            spec mẫu, LISP mẫu (tốt/xấu), DXF giả lập
packaging/windows/       build.ps1 (PyInstaller onedir + zip), install.ps1/uninstall.ps1, AI-AutoCAD.iss (Inno Setup),
                         app_entry.py, make_icon.py
packaging/winget/        manifest winget (schema 1.28) cho microsoft/winget-pkgs
```

## Kiểm thử

```bash
python tests/test_kit.py                       # mọi hệ điều hành, AutoCAD giả lập
```
```bash
python tests\windows\run_windows_tests.py      # Windows: AutoCAD COM giả lập (tests/windows/fake_acad_com.py)
```
```bash
python tests\windows\run_real_autocad.py       # Windows + CAD thật; ZWCAD: đặt AI_CAD_PROGID=ZWCAD.Application
```
```bash
python tests\windows\run_real_undo.py          # Windows + CAD thật: duyệt thao tác rủi ro, hoàn tác đúng bước của AI
```

```bash
AI_CAD_MCP_TOKEN=<token> python tests/agent/hard_scenarios.py --mcp http://<máy-CAD>:8765/mcp --new-doc-cmd "<lệnh tạo bản vẽ mới>"   # Claude thật + CAD thật, 5 tình huống khó
```

Bộ eval (24 tác vụ vẽ, chấm bằng hình học thật, báo pass@k/pass^k): xem [evals/README.md](evals/README.md).
```bash
python evals/run.py --mode reference
```
```bash
python evals/run.py --mode agent --agent-client replay      # vòng tool-use của agent nhúng (ứng dụng chat), 0 token
```

Hai lệnh Windows phải chạy trong phiên desktop (không chạy qua SSH/dịch vụ), vì COM giữa các tiến trình, cửa sổ và chụp màn hình đều gắn với phiên đăng nhập.

## Giới hạn

- AutoCAD LT không có COM, nên không điều khiển trực tiếp được (xem tài liệu nhúng, mục 6). Ứng dụng chat cũng vậy.
- Ứng dụng chat chưa có khung chat nằm trong AutoCAD (palette .NET); cửa sổ chat là ứng dụng riêng đặt cạnh AutoCAD.
- `AI-AutoCAD.exe` chưa ký số (SmartScreen cảnh báo lần đầu) và chưa tự cập nhật; ứng dụng chỉ báo có bản mới.
- Eval `--mode agent` với Claude API thật chưa được chạy (cần khoá API); bản phát lại lời giải tham chiếu đã đạt 24/24.
- `lint_lisp` là lưới an toàn cho lỗi vô ý, **không phải sandbox bảo mật**.
- Quy tắc trong tiêu chuẩn mẫu và validator chỉ là ví dụ; cần thay bằng TCVN/QCVN và tiêu chuẩn của công ty.
- Bản vẽ do AI tạo phải được kỹ sư kiểm tra trước khi dùng cho hồ sơ chính thức.

## License

[MIT](LICENSE)
