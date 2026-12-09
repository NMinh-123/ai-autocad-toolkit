# NHÚNG AI VÀO AUTOCAD: MCP + LLM + LISP

Gõ `AI` ngay trong AutoCAD, nói bằng tiếng Việt; Claude tự lên kế hoạch, viết LISP, vẽ, nhờ bạn click điểm khi cần, và tự chụp màn hình để soát kết quả.

---

## 1. Vì sao không cho AI "cầm chuột" để vẽ?

| | AI điều khiển chuột theo pixel | AI điều khiển qua API (LISP/COM): **cách dùng ở đây** |
|---|---|---|
| Độ chính xác | Sai vài pixel, tương đương sai cm hoặc m tuỳ mức zoom | Chính xác tới số thập phân, đúng đơn vị mm |
| Bắt điểm (OSNAP) | Không chắc bắt đúng | Toạ độ tuyệt đối; khi cần thì **người dùng click** (`getpoint`, có OSNAP) |
| Ổn định | Hỏng khi đổi giao diện, độ phân giải, zoom hoặc theme | Không phụ thuộc giao diện |
| Tốc độ | Mỗi bước phải chụp màn hình rồi suy luận | Hàng trăm đối tượng chỉ trong một lần gọi |
| Hoàn tác | Từng thao tác lẻ | Một nhóm UNDO cho mỗi yêu cầu, gõ `U` một lần |

Vì vậy, mỗi kênh có một việc riêng:
- **Vẽ:** API (LISP).
- **Nhìn:** ảnh chụp cửa sổ AutoCAD (`acad_screenshot`), để AI tự soát lỗi.
- **Chuột/phím thật:** chỉ cho **hộp thoại không có API**, ví dụ cửa sổ của phần mềm chuyên ngành. Mặc định **tắt**; bật bằng `AI_CAD_ALLOW_UI=1`.

---

## 2. Kiến trúc

```
┌──────────────────────── AutoCAD (Windows, bản đầy đủ) ────────────────────────┐
│  Startup Suite: ai_std.lsp (hàm ai:*) + ai_bridge.lsp (lệnh AI, AIRESET)       │
│                                                                                │
│  Command: AI ↵  "Vẽ cột 220x220 tại điểm tôi chọn"                             │
│      │ ghi file %TEMP%\ai_cad\inbox\req_*.txt rồi trả về ngay (AutoCAD rảnh)   │
└──────┼──────────────────────────────────────────────▲─────────────────────────┘
       │                                              │ COM: SendCommand (load job.lsp)
       ▼                                              │      Utility.Prompt (trả lời)
┌──────────────── ai-autocad-agent (Python) ──────────┴───────────┐
│  vòng tool-use với Claude (claude-opus-5-5)                      │
│   acad_status · acad_list_entities · acad_pick_point             │
│   acad_run_lisp ──► CỔNG KIỂM TRA (lint_lisp)                    │
│        ├ lỗi / hàm Common Lisp / hàm bị chặn → từ chối, AI tự sửa │
│        └ ERASE/PURGE/entdel/QSAVE → cần confirm_risky (hỏi người) │
│   acad_draw_plan (DSL) · acad_screenshot (AI tự soát)            │
│   [acad_ui_click / acad_ui_type: chỉ khi AI_CAD_ALLOW_UI=1]      │
└──────────────────────────────────────────────────────────────────┘
          ▲  cùng các tool đó cũng có trong MCP server (ai-autocad-mcp)
          │
   Claude Desktop / Claude Code (điều khiển AutoCAD từ bên ngoài)
```

**Hai cách dùng, chung một bộ tool** (`src/ai_autocad/bridge/live_tools.py`):
- **Nhúng:** gõ lệnh `AI` trong AutoCAD, `ai-autocad-agent` xử lý. Cần API key Anthropic.
- **Từ bên ngoài:** chat trong Claude Desktop hoặc Claude Code, qua MCP server `ai-autocad` (các tool `acad_*`). Không cần API key riêng.

**Chi tiết kỹ thuật quan trọng:**
- Lệnh `AI` **không chờ** câu trả lời. Nếu LISP đứng chờ HTTP hay chờ agent thì AutoCAD bị khoá, agent không gửi được lệnh COM, và hai bên chờ nhau mãi (deadlock). Vì vậy dùng file inbox, và agent trả lời bằng `Utility.Prompt`.
- Giá trị trả về của LISP được lấy qua file kết quả: `ai:bridge-run` bọc mã trong `vl-catch-all-apply`, ghi `OK`/`ERR` ra file tạm rồi đổi tên nguyên khối, để Python không đọc phải file đang ghi dở.
- COM hay báo "Call was rejected" khi AutoCAD bận, nên mỗi lần gọi đều tự thử lại.
- `(ai:begin)`/`(ai:end)` tạo một nhóm UNDO và cài `*error*` cục bộ. AutoLISP dùng phạm vi động (dynamic scope), nên handler này không đè lên `*error*` của KetcauSoft hay của ứng dụng khác.

---

## 3. Cài đặt trên Windows

**Yêu cầu:**
- Windows 10/11.
- **AutoCAD bản đầy đủ** (2021 trở lên; mọi bản dựng trên AutoCAD như Civil 3D cũng được). **AutoCAD LT không có COM**, xem mục 6.
- Python 3.10 trở lên.

1. **Cài kit:**
   ```bash
   pip install "ai-autocad-toolkit[all] @ git+https://github.com/NMinh-123/ai-autocad-toolkit.git"
   ```
2. **Tạo thư mục job cố định** và khai báo nó là thư mục tin cậy, để SECURELOAD không hỏi mỗi lần chạy:
   ```bash
   mkdir C:\ai_cad\jobs
   setx AI_CAD_JOBS C:\ai_cad\jobs
   ```
   Trong AutoCAD: `OPTIONS` → Files → **Trusted Locations** → thêm `C:\ai_cad\jobs`. Chỉ thêm đúng thư mục này, không thêm cả `%TEMP%`.
3. **Sinh và nạp thư viện:**
   - Chạy `ai-autocad setup` (có thể thêm `--dir C:\ai_cad`), lệnh này tạo `ai_std.lsp`, `ai_bridge.lsp` và thư mục `jobs`.
   - Trong AutoCAD: `APPLOAD` → **Startup Suite** → thêm hai file `.lsp` đó.
4. **Cách A (nhúng):**
   ```bash
   setx ANTHROPIC_API_KEY sk-ant-...
   ai-autocad-agent
   ```
   Để cửa sổ này chạy. Trong AutoCAD gõ `AI`, ví dụ: *"Vẽ mặt cắt dầm 220x400 tỉ lệ 1/25, lớp bảo vệ 25, 3 thanh dưới phi 18, đặt tại điểm tôi chọn"*.
5. **Cách B (Claude Desktop):** chạy `ai-autocad mcp-config`, rồi dán khối JSON in ra vào
   `claude_desktop_config.json`. Lệnh này tự điền đường dẫn Python; chạy sau `setx AI_CAD_JOBS` để có luôn biến đó.
6. **(Tuỳ chọn) Cho phép chuột/phím thật** khi cần thao tác hộp thoại:
   ```bash
   setx AI_CAD_ALLOW_UI 1
   ```
   Khi bật, AI có thêm `acad_ui_click`/`acad_ui_type`, toạ độ tính theo ảnh chụp cửa sổ AutoCAD. Chỉ bật khi bạn ngồi trước máy để quan sát.

**Thử không cần AutoCAD** (mọi hệ điều hành):
```bash
set AI_CAD_BACKEND=fake
set AI_CAD_FAKE_POINTS=0,0;5000,3000
ai-autocad-agent --once "Vẽ khung 5000x3000"
```
Backend giả lập có một trình thông dịch AutoLISP thu nhỏ, ghi kết quả vào DXF và render ảnh.

---

## 4. Lớp an toàn

| Lớp | Bảo vệ khỏi |
|---|---|
| `lint_lisp` bắt buộc trước khi chạy | Lỗi cú pháp, hàm Common Lisp, hàm bịa; **chặn** xoá/đổi tên file, shell, registry, COM, VBA, NETLOAD, APPLOAD, kể cả kiểu gọi lén `(apply 'vl-file-delete ...)` |
| `confirm_risky` | ERASE, PURGE, entdel, vla-delete, QSAVE, SAVEAS, CLOSE, LAYDEL... không chạy nếu người dùng chưa đồng ý |
| Nhóm UNDO cho mỗi yêu cầu | Vẽ sai thì gõ `U` một lần |
| Chuột/phím mặc định tắt | AI không thể bấm lung tung ngoài AutoCAD; toạ độ click bị giới hạn trong cửa sổ AutoCAD |
| Thư mục job riêng + Trusted Locations | Không phải tắt SECURELOAD |
| Giới hạn số bước (`AI_CAD_MAX_STEPS`, mặc định 25) | Vòng lặp AI không chạy mãi |

**Lưu ý:**
- Cổng kiểm tra chặn được lỗi **vô ý**, nhưng **không phải sandbox bảo mật**: mã cố tình né qua `eval`/`read` chỉ bị cảnh báo.
- Nên thử trên bản sao bản vẽ trước khi dùng cho hồ sơ thật.

---

## 5. Đã kiểm thử những gì

**Đã chạy thử trên Linux với backend giả lập:**
- **MCP stdio:** 6 tool `acad_*`.
  - Nhờ người dùng chọn điểm: trả về đúng toạ độ.
  - LISP đúng: vẽ dầm và chữ, truy vấn lại được đối tượng với khung bao chính xác.
  - LISP sai (`let` + `vl-file-delete`): **bị từ chối**.
  - `ERASE` khi chưa xác nhận: **bị chặn, yêu cầu hỏi người dùng**.
  - `acad_draw_plan`: vẽ đủ 5 phòng. Ảnh chụp trả về dạng image.
- **Vòng lặp agent** với client Claude giả lập (stub):
  - Gọi 2 tool song song.
  - AI viết `let`, bị chặn, nhận lỗi và tự sửa sang AutoLISP đúng; vẽ cột; tự chụp ảnh soát; trả lời cuối.
- **Luồng inbox:** file yêu cầu tiếng Việt (UTF-8) được đọc và xoá; câu trả lời được gửi về dòng lệnh; `AIRESET` xoá ngữ cảnh.
- **Hồi quy:** các bài thử cũ của `lint_lisp`/`harden_lisp` vẫn cho kết quả như trước sau khi parser được nâng cấp để giữ dấu quote.

**CHƯA kiểm thử (cần máy Windows có AutoCAD):**
- `src/ai_autocad/bridge/com_backend.py`: SendCommand, đọc file kết quả, thử lại khi COM bận, chụp cửa sổ, chuột/phím.
- `src/ai_autocad/lisp/ai_bridge.lsp` chạy trong AutoCAD thật (đặc biệt tham số mã hoá `"utf8"` của `open`, có từ AutoCAD 2021; bản cũ hơn sẽ tự quay về ANSI).
- Gọi Claude API thật, vì máy phát triển chưa cấu hình API key.

**Gợi ý bài thử đầu tiên trên Windows:**
1. `acad_status`
2. `acad_run_lisp` với `(+ 1 2)`
3. `acad_pick_point`
4. Vẽ một đường bằng `ai:line`
5. `acad_screenshot`

---

## 6. AutoCAD LT thì sao?

AutoCAD LT 2024 trở lên chạy được AutoLISP, nhưng **không có COM/.NET**, nên Python không gửi được lệnh vào. Có hai hướng:
- Dùng cách của MCP server cộng đồng `puran-water/autocad-mcp`: một lệnh dispatcher trong LT đọc file job, kích hoạt bằng cách giả lập phím (kém ổn định hơn).
- Dùng bản AutoCAD đầy đủ cho máy chạy AI, còn các máy LT chỉ nhận bản vẽ.

---

## 7. Hướng phát triển

- **Plugin .NET (C#) thay cho file IPC:** ổn định hơn, có **khung chat dạng palette** ngay trong AutoCAD, gọi được `ExecuteInCommandContextAsync`; đóng gói thành `.bundle` để cài một lần.
- **Thêm DSL kết cấu** (mặt cắt dầm, cột, móng) để AI vẽ chi tiết chuẩn bằng `acad_draw_*` thay vì tự viết LISP từng lần.
- **Tự động hoá hộp thoại KetcauSoft** bằng `acad_ui_*` (nhập số liệu, bấm nút), kết hợp ảnh chụp, cho những bước KetcauSoft không có API.
- **Nhật ký kiểm toán (audit log):** lưu mọi LISP đã chạy, ai yêu cầu và kết quả, để truy vết.
