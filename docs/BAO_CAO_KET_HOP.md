# BÁO CÁO: KẾT HỢP MCP VỚI QUY TRÌNH "AI VIẾT LISP + KETCAUSOFT"

> **Ghi chú (bản đóng gói 0.1.0):** mã nguồn nay nằm trong `src/ai_autocad/`; các lệnh `python cli.py ...` được thay bằng `ai-autocad ...` (xem [README](../README.md)).

**Bối cảnh:** người dùng đang dùng KetcauSoft để thiết kế kết cấu và nhờ AI (ChatGPT/Claude) viết LISP cho các việc lặp lại trong AutoCAD.
**Câu hỏi:** MCP `ai-autocad` nên **kết hợp** với quy trình này thế nào, thay vì thay thế nó?
**Ngày:** 12/2026. Kèm theo là các tool mới trong `mcp_server.py`, đã chạy thử.

---

## 1. Tóm tắt

- **Không thay KetcauSoft, không bỏ LISP do AI viết.** KetcauSoft là bộ phần mềm thiết kế kết cấu theo TCVN (RCCd cho cột/vách, RCB cho dầm, RCS cho sàn, CTK thống kê thép, hỗ trợ ETABS...). Phần tính toán và triển khai chuyên ngành đó vừa khó làm lại, vừa cần độ tin cậy cao. LISP do AI viết thì rất linh hoạt cho việc vặt.
- **MCP đóng vai "lớp kiểm soát chất lượng chung"**, đặt giữa AI, AutoCAD và mọi nguồn bản vẽ:
  1. **Cổng kiểm tra LISP:** soát LISP do AI viết *trước khi* người dùng nạp vào AutoCAD.
  2. **Thư viện LISP chuẩn** `ai_std.lsp`: LISP do AI viết gọi các hàm này để tự động đúng layer, có UNDO và có xử lý lỗi.
  3. **Kiểm tra tiêu chuẩn CAD** cho mọi bản vẽ (KetcauSoft, người vẽ, AI), kèm LISP sửa lỗi tự sinh.
  4. **Sinh bản vẽ theo DSL** (đã có) cho loại bản vẽ mới, lặp lại, cần đúng chuẩn.
- **Một file tiêu chuẩn** `standards/cad_standard.json` là nguồn duy nhất cho cả thư viện LISP lẫn bộ kiểm tra. Đổi tiêu chuẩn ở một chỗ thì mọi nơi đều theo.

---

## 2. Vấn đề của quy trình hiện tại

| Vấn đề | Nguồn gốc | Hậu quả |
|---|---|---|
| LISP do AI viết lỗi cú pháp hoặc dùng hàm Common Lisp (`let`, `loop`, `format`...) | AI trộn các phương ngữ Lisp với nhau | Nạp không được; phải hỏi lại AI nhiều vòng |
| AI bịa tên hàm (`vlax-get-thep-length`...) | AI ảo giác | Lỗi chỉ lộ ra khi chạy giữa chừng |
| LISP có lệnh nguy hiểm (xoá file, `ERASE` diện rộng, `PURGE`, lưu đè) | Người dùng không đọc kỹ code | Mất dữ liệu |
| Thiếu `*error*` handler và nhóm UNDO | AI hiếm khi tự thêm | Bấm Esc là OSMODE và các biến khác bị kẹt; hoàn tác phải Ctrl+Z hàng trăm lần |
| Mỗi đoạn LISP một kiểu layer, màu, cỡ chữ | Không có tiêu chuẩn chung | Bản vẽ lẫn lộn; hồ sơ không đồng nhất |
| Bản vẽ từ KetcauSoft, người vẽ và AI gộp chung không ai soát | Không có bước kiểm tra tự động | Layer lạ, đối tượng trên layer 0, chữ sai cỡ khi in |

Nhóm lỗi LISP ở trên khớp với các quan sát đã được công bố: LISP do AI sinh hay dùng hàm không tồn tại, nhầm hàm Common Lisp, và không khôi phục biến hệ thống khi bấm Esc. Autodesk cũng khuyến cáo không chạy file LISP chưa kiểm tra.

---

## 3. Kiến trúc kết hợp: ba "làn"

```
                        ┌──────────────────────────────────────────┐
                        │  standards/cad_standard.json (1 nguồn)   │
                        │  layer · màu · linetype · cỡ chữ · alias │
                        └───────┬──────────────────┬───────────────┘
                                │ sinh             │ luật
                                ▼                  ▼
  Kỹ sư ──► Claude/AI ──► MCP ai-autocad ─────────────────────────────────────────┐
                │                                                                  │
   ┌────────────┼──────────────────────┬──────────────────────────────┐           │
   ▼            ▼                      ▼                              │           │
 Làn A        Làn B                  Làn C                            │           │
 Bản vẽ MỚI   Việc VẶT trên          KIỂM TRA bản vẽ                   │           │
 lặp lại      bản vẽ đang mở         từ mọi nguồn                      │           │
 (DSL)        (AI viết LISP)                                          │           │
   │            │                      ▲          │                   │           │
 validate     lint_lisp ─ lỗi ─► AI sửa │          ▼                   │           │
 build        harden_lisp              │   check_cad_standard ─► make_fix_lisp     │
 preview        │                      │                              │           │
   ▼            ▼                      │                              ▼           │
  DXF/LSP   LSP đã gia cố  ──► AutoCAD (nạp sẵn ai_std.lsp) ◄── LSP sửa layer       │
                                   ▲                                              │
                                   │ RCCd / RCB / RCS / CTK ...                   │
                              KetcauSoft (giữ nguyên: tính toán + triển khai)      │
                                   │                                              │
                                   └─ DWG → DXF (SAVEAS / ODA) ───────────────────┘
```

### Phân luồng công việc

| Việc cụ thể | Ai làm | Làn |
|---|---|---|
| Tính toán, triển khai chi tiết dầm, cột, sàn, móng; thống kê thép | **KetcauSoft** | Giữ nguyên |
| Đếm thanh thép, đổi layer, đánh số, ghi chú hàng loạt, offset lớp bảo vệ, xuất bảng | **AI viết LISP**, đi qua `lint_lisp` và `harden_lisp` | B |
| Gộp bản vẽ từ nhiều nguồn, soát trước khi phát hành | `check_cad_standard` → `make_fix_lisp` | C |
| Mặt bằng điển hình, chi tiết chuẩn lặp lại | `build_drawing` (DSL) | A |
| Bản vẽ mới hoàn toàn, mỗi lần một kiểu | Kỹ sư (+ AI-LISP cho từng bước) | B |

**Quy tắc chọn làn:**
- Nếu phần mềm chuyên ngành đã làm được thì để nó làm.
- Nếu là việc lặp lại nhiều và có cấu trúc rõ thì dùng DSL (làn A).
- Nếu là việc vặt, mỗi lần một kiểu thì dùng LISP do AI viết, nhưng bắt buộc qua cổng kiểm tra (làn B).
- Mọi bản vẽ, bất kể nguồn nào, đều qua kiểm tra tiêu chuẩn trước khi phát hành (làn C).

---

## 4. Thành phần đã xây

| Tool MCP | Chức năng | Code |
|---|---|---|
| `get_lisp_std` | Sinh `ai_std.lsp` từ tiêu chuẩn; trả tài liệu API và mẫu lệnh cho AI | `toolkit/cad_standard.py` |
| `lint_lisp` | Kiểm tra tĩnh, không chạy code: ngoặc/chuỗi, hàm Common Lisp, hàm bịa, hàm hoặc lệnh bị **chặn** (xoá file, shell, registry, COM, VBA, NETLOAD...), **cảnh báo** lệnh rủi ro (ERASE, PURGE, QSAVE...), thiếu `*error*` hoặc UNDO, `ssget "X"` | `toolkit/lisp_gate.py` |
| `harden_lisp` | Tự chèn `(ai:begin)` / `(ai:end)` và `*error*` cục bộ vào mọi lệnh `c:XXX`; từ chối nếu code còn lỗi | `toolkit/lisp_gate.py` |
| `check_cad_standard` | Soát DXF: layer lạ kèm gợi ý layer chuẩn, đối tượng trên layer 0, màu không ByLayer, cỡ chữ khi in sai chuẩn theo tỉ lệ bản vẽ, thuộc tính layer chuẩn bị sửa; cho điểm tuân thủ 0–100 | `toolkit/cad_standard.py` |
| `make_fix_lisp` | Sinh LISP chạy trong bản vẽ gốc (cả DWG) để chuyển đối tượng về layer chuẩn, có UNDO; LISP sinh ra đã qua lint | `toolkit/cad_standard.py` |
| *(đã có)* `get_spec_schema`, `validate_spec`, `build_drawing`, `preview_drawing`, `inspect_dxf` | Làn A và xem tổng quan DXF | |

**Thiết kế `ai_std.lsp`:** AutoLISP dùng phạm vi động (dynamic scope). Vì vậy khi `ai:begin` gán `*error*`, nó gán vào biến `*error*` *cục bộ* của lệnh đang chạy. Handler tự hết hiệu lực khi lệnh kết thúc, không đè lên `*error*` toàn cục của KetcauSoft hay của phần mềm khác.

---

## 5. Kết quả thử nghiệm

Tất cả các tool đều được gọi qua MCP client thật, kết nối stdio như Claude Desktop/Claude Code.

**Làn B: 4 đoạn LISP mô phỏng kiểu AI hay viết** (thư mục `examples/lisp/`)

| File | Kết quả `lint_lisp` |
|---|---|
| `ai_bad.lsp` | **Không đạt**, 5 lỗi: `let`, `loop`, `incf`, `format` (Common Lisp) và chặn `vl-file-delete`. 4 cảnh báo: `ERASE`, hàm bịa `vlax-get-thep-length`, thiếu `*error*`, thiếu UNDO. 1 lưu ý về `ssget "X"`. `harden_lisp` từ chối gia cố. |
| `ai_broken.lsp` | **Không đạt**: chuỗi không đóng ở dòng 2 |
| `ai_plain.lsp` | Đạt nhưng có 2 cảnh báo (thiếu `*error*`, thiếu UNDO). Sau `harden_lisp`: lint lại **0 cảnh báo** |
| `ai_good.lsp` (dùng `ai:*`) | Đạt, 0 cảnh báo |

**Làn C: bản vẽ dầm 220×400 giả lập "kiểu cũ"** (`examples/make_ketcau_like_dxf.py`). Đây **không phải** file xuất từ KetcauSoft thật.
- Điểm tuân thủ ở tỉ lệ 1/25 là **37,6/100**.
- Phát hiện 6 layer lạ; 5 layer tự gợi ý được đích: `BT`→`S-CONC`, `THEP`/`THEP DAI`→`S-REBR`, `DIM`→`S-ANNO-DIMS`, `TEXT`→`S-ANNO-TEXT`. Layer `NET MANH` chưa có gợi ý, cần bổ sung alias.
- 2 đối tượng nằm trên layer 0; 2 đối tượng có màu gán cứng; 2 dòng chữ khi in cao 2,4 mm và 1,6 mm, lệch chuẩn.
- `make_fix_lisp` sinh lệnh `AIFIXLAYER`; lint đạt với 0 cảnh báo.
- Bản vẽ do làn A sinh ra (`nha_pho.dxf`) đạt **100/100**.

**Tự kiểm tra:** chính `ai_std.lsp` cũng qua lint, không có lỗi.

**Chưa kiểm chứng:**
- Chưa chạy các file LSP trong AutoCAD thật, vì máy thử nghiệm là Linux.
- Chưa có bản vẽ thật xuất từ KetcauSoft.

---

## 6. Tích hợp với KetcauSoft trong thực tế

1. **Lấy danh sách layer thật của KetcauSoft:** xuất 3–5 bản vẽ (RCCd, RCB, RCS, CTK) ra DXF bằng `SAVEAS`/`DXFOUT`, hoặc dùng ODA File Converter cho cả thư mục. Chạy `inspect_dxf` và `check_cad_standard` trên các file đó.
2. **Cập nhật `layer_aliases`** trong `cad_standard.json` theo layer của KetcauSoft. Cách khác là chấp nhận layer KetcauSoft làm chuẩn, tức đưa chúng vào mục `layers`. Hướng này hợp lý nếu công ty đã quen bộ layer đó.
3. **Khai báo lệnh và hàm của KetcauSoft** (nếu có lệnh AutoCAD gọi từ LISP) vào `extra_functions` khi gọi `lint_lisp`, để linter không báo nhầm là "hàm bịa".
4. **Thứ tự chuẩn trước khi phát hành:**
   1. KetcauSoft triển khai bản vẽ.
   2. AI-LISP (đã qua cổng kiểm tra) chỉnh các việc vặt.
   3. `check_cad_standard`, rồi `AIFIXLAYER` nếu cần.
   4. Kỹ sư duyệt.
5. **Không can thiệp vào phần tính toán, thống kê** của KetcauSoft. MCP chỉ đọc và kiểm tra đầu ra, và chỉ chuyển layer (không sửa hình học).

---

## 7. Lộ trình

| Bước | Việc | Thời gian |
|---|---|---|
| 1 | Nạp `ai_std.lsp` vào Startup Suite trên máy kỹ sư; dặn AI dùng mẫu `(ai:begin)…(ai:end)`; mọi LISP do AI viết phải qua `lint_lisp` | 1 tuần |
| 2 | Chuẩn hoá `cad_standard.json` theo bản vẽ KetcauSoft thật và tiêu chuẩn công ty; chạy `check_cad_standard` hàng loạt trên hồ sơ cũ để đo hiện trạng | 2–3 tuần |
| 3 | **Cầu nối trực tiếp với AutoCAD** (chỉ Windows): MCP gửi LISP *đã qua lint* vào AutoCAD đang mở bằng file IPC, theo cách các MCP server cộng đồng đang làm, nhưng **bắt buộc qua cổng kiểm tra** trước khi chạy. Các server đó hiện chạy LISP tuỳ ý mà không kiểm tra. | 3–4 tuần |
| 4 | Mở rộng DSL sang chi tiết kết cấu chuẩn (mặt cắt dầm, cột, móng) cho những gì KetcauSoft *không* làm; thêm luật TCVN (lớp bảo vệ, khoảng hở thép) | 1–2 tháng |
| 5 | Kiểm tra trước khi phát hành hàng loạt (batch QA) cho cả thư mục hồ sơ; báo cáo điểm tuân thủ theo dự án | 2 tuần |

---

## 8. Giới hạn

- `lint_lisp` là **phân tích tĩnh**: nó bắt được lỗi cú pháp, phương ngữ, hàm lạ và lệnh nguy hiểm, nhưng **không** chứng minh logic đúng. Kỹ sư vẫn phải chạy thử trên bản sao bản vẽ.
- Danh sách hàm AutoLISP tích hợp sẵn chưa đầy đủ: hàm hợp lệ nhưng ít gặp có thể bị *cảnh báo* (không bị chặn). Có thể bổ sung qua `extra_functions`.
- Danh sách chặn có thể bị lách nếu AI cố ý viết code né (ví dụ ghép chuỗi tên hàm rồi gọi qua `eval`). Cổng kiểm tra là lưới an toàn cho lỗi *vô ý*, không phải sandbox bảo mật.
- `check_cad_standard` hiện chỉ soát model space và chưa soát chữ bên trong DIMENSION/BLOCK. Khi không truyền `scale`, tỉ lệ được *tự suy ra* nên có thể nhầm nếu bản vẽ trộn nhiều tỉ lệ.
- Các ví dụ layer kiểu KetcauSoft là **giả lập**. Cần bản vẽ thật để hiệu chỉnh.

---

## 9. Nguồn

- KetcauSoft – [Trang chủ](https://www.ketcausoft.com/) · [Quy trình thiết kế kết cấu dùng KetcauSoft](https://ketcausoft.com/thuvien/posts/quy-trinh-thiet-ke-ket-cau-su-dung-phan-mem-ketcausoft) · [KCS Inside](https://ketcausoft.com/phanmem/posts/kcs-inside-quan-ly-cac-phan-mem-ketcausoft) · [KCS Structural Modelling](https://ketcausoft.com/tintuc/posts/phat-hanh-phan-mem-kcs-structural-modelling) · [Danh sách phần mềm](https://www.ketcausoft.com/thuvien/theloai/7)
- Lỗi thường gặp của LISP do AI sinh – [draftsperson.net: AI-generated AutoLISP – what breaks](https://blog.draftsperson.net/ai-generated-autolisp-what-breaks/)
- Autodesk – [Khuyến cáo an toàn khi chạy LISP (AutoCAD LT 2026)](https://help.autodesk.com/cloudhelp/2026/ENU/AutoCAD-LT/files/GUID-E2650742-110A-4B87-809E-C32166F6167E.htm)
- MCP chạy LISP trong AutoCAD – [puran-water/autocad-mcp](https://github.com/puran-water/autocad-mcp) · [hvkshetry/autocad-mcp README](https://cdn.jsdelivr.net/gh/hvkshetry/autocad-mcp@main/README.md) · [autocad-validation-mcp](https://glama.ai/mcp/servers/agtmwebtoon/autocad-validation-mcp)
- Báo cáo tổng quan trước: [BAO_CAO_AI_AutoCAD.md](BAO_CAO_AI_AutoCAD.md)
