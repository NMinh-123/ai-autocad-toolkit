# BÁO CÁO NGHIÊN CỨU: ỨNG DỤNG AI VÀO VẼ AUTOCAD

> **Ghi chú (bản đóng gói 0.1.0):** mã nguồn nay nằm trong `src/ai_autocad/`; các lệnh `python cli.py ...` được thay bằng `ai-autocad ...` (xem [README](../README.md)).

**Phạm vi:** Các quốc gia dẫn đầu về AI (Mỹ, Trung Quốc, Đức/EU, Nhật Bản, Hàn Quốc, Anh, Canada)
**Kết quả:** (1) cách các nước đang làm, (2) công nghệ để xây một toolkit, (3) cách ứng dụng và lộ trình triển khai
**Ngày:** 12/2026. Kèm theo báo cáo là một prototype chạy được, nằm trong thư mục này.

---

## 1. Tóm tắt

1. **Không có "AI vẽ thay hoàn toàn".** Ở các nước đi đầu, AI đang được dùng theo 3 lớp: *trợ lý trong phần mềm* (copilot), *sinh mã/lệnh để tự động hoá CAD*, và *mô hình nền tảng hình học* (vẫn đang nghiên cứu). Người kỹ sư vẫn chịu trách nhiệm và duyệt bản vẽ.
2. **Cách làm thực tế và hiệu quả nhất hiện nay:** LLM **không vẽ trực tiếp**. Nó sinh ra một **bản mô tả có cấu trúc** (JSON/DSL), bản mô tả này được **kiểm tra bằng luật** (hình học, quy chuẩn), rồi được **biên dịch** sang DWG/DXF hoặc AutoLISP/.NET. Lỗi được gửi lại cho LLM tự sửa. Mỹ (Autodesk, Zoo), Trung Quốc (Pinlan) và giới nghiên cứu (CAD-Recode, CADCodeVerify) đều đi theo hướng "AI sinh mã/cấu trúc, máy kiểm chứng".
3. **Giao thức kết nối đang thống nhất về MCP** (Model Context Protocol). Autodesk Assistant dùng MCP. Cộng đồng mã nguồn mở đã có nhiều MCP server cho AutoCAD, cho phép Claude/GPT điều khiển AutoCAD hoặc sinh DXF không cần cài AutoCAD.
4. **Khuyến nghị cho doanh nghiệp Việt Nam:** bắt đầu bằng toolkit "LLM → DSL → validator → DXF/AutoLISP" cho **một loại bản vẽ lặp lại nhiều** (mặt bằng điển hình, bản vẽ chi tiết chuẩn, sơ đồ điện/P&ID, khung tên/bố trí sheet). Đo kết quả trong 2–3 tháng rồi mới mở rộng.

---

## 2. Bức tranh theo quốc gia

| Quốc gia | Bên tiêu biểu | Đang làm gì | Ý nghĩa với ta |
|---|---|---|---|
| **Mỹ** | **Autodesk** (AutoCAD, Forma, Fusion) | *Autodesk Assistant* trong AutoCAD: trợ lý hội thoại hiểu ngữ cảnh bản vẽ, kiểm tra tiêu chuẩn CAD; dùng **MCP** để nối AI với API của Autodesk. *Markup Assist* đọc ghi chú markup và thực thi lệnh như MOVE/COPY/DELETE. *Neural CAD* (AU 2025): mô hình nền tảng sinh/suy luận trực tiếp trên hình học 2D/3D, đưa vào Fusion và Forma (chuyển giữa khối massing và mặt bằng). *Project Bernini* (2024): sinh khối 3D từ ảnh/văn bản/point cloud. | Hướng chính thống: AI nằm trong phần mềm, có MCP để bên thứ ba cắm vào. Một số tính năng vẫn là Tech Preview và khác nhau theo khu vực. |
| **Mỹ** | **Zoo (KittyCAD)** | *Text-to-CAD*: sinh mô hình B-rep (STEP) chỉnh sửa được từ văn bản, có API và bản mã nguồn mở. | Chứng minh mô hình "AI sinh **mã CAD** (KCL), không sinh lưới tam giác" hiệu quả. |
| **Mỹ / Canada** | **Augmenta** (Toronto) | AI tự thiết kế hệ thống điện toà nhà, xuất ra mô hình BIM chi tiết; dự án đầu tiên là trường tiểu học ở Michigan; mở rộng sang HVAC, cấp thoát nước. | Ví dụ AI theo **chuyên ngành hẹp + tối ưu theo luật** thành công thương mại. |
| **Mỹ (mã nguồn mở)** | puran-water/autocad-mcp, CAD-MCP, Easy-MCP-AutoCad... | MCP server cho AutoCAD LT 2024+: LLM sinh và chạy **AutoLISP**; có backend **ezdxf** sinh DXF trên Linux/macOS không cần AutoCAD. | Có thể dùng ngay để thử nghiệm với Claude Desktop/Claude Code. |
| **Trung Quốc** | **Pinlan (品览) – nền tảng AI CAD "筑绘通"**; ZWCAD, GstarCAD | "Kỹ sư AI" vẽ bản vẽ thi công cho xây dựng, điện lực, đóng tàu; báo chí nói hơn 300 doanh nghiệp dùng, giảm khoảng 90% việc chỉnh sửa (số liệu do báo chí đưa, chưa kiểm chứng độc lập). Thâm Quyến dùng **AI thẩm tra bản vẽ** từ 2021. Có nghiên cứu CorbuAI (GAN + Stable Diffusion) đi từ mặt bằng sang mặt đứng. | Trung Quốc mạnh ở **dữ liệu bản vẽ lớn + bài toán hẹp theo ngành + thẩm tra tự động**. Đây là mô hình gần với Việt Nam nhất (DWG phổ biến, nhiều bản vẽ lặp lại). |
| **Đức / EU** | **Siemens** (NX, Designcenter) | *Design Copilot NX* (2025): hỏi đáp bằng ngôn ngữ tự nhiên, gợi ý cách làm tốt; dự đoán PMI, chọn mặt/cạnh tương tự (12/2025). | Hướng "copilot cho kỹ sư" trong cơ khí/sản xuất, tập trung vào độ tin cậy. |
| **Nhật Bản / Hàn Quốc** | Tổng thầu lớn, JAIST | Thiếu lao động nên đẩy mạnh thiết kế tự động và quy trình thiết kế→xin phép (theo báo cáo thị trường, cần kiểm chứng thêm); JAIST nghiên cứu sinh hình kiến trúc có RAG để đúng chi tiết tầng/mặt đứng. Autodesk Assistant có bản tiếng Nhật và tiếng Hàn. | Áp dụng thận trọng, gắn với **tiêu chuẩn nội bộ** và quy trình duyệt. |
| **Học thuật (toàn cầu)** | CAD-Recode, CADCodeVerify, Text2CAD-Bench, STEP-LLM, FutureCAD, CADmium, EvoCAD | Xu hướng 2025–2026: LLM sinh **mã CAD (CadQuery/Python)** thay vì sinh hình trực tiếp; dùng **VLM nhìn ảnh render để tự sửa**; fine-tune + học tăng cường (RL). Gần như chưa có công trình nào cho **bản vẽ 2D/DXF**. | Khoảng trống 2D/DXF là **cơ hội**: đây đúng là phần lớn công việc AutoCAD tại Việt Nam. |

---

## 3. Năm hướng kỹ thuật đang được dùng

| # | Hướng | Mô tả | Độ chín | Khi nào dùng |
|---|---|---|---|---|
| A | **Copilot trong phần mềm** | Autodesk Assistant, Markup Assist, Smart Blocks, Siemens Copilot | Thương mại, đã dùng được | Hỏi lệnh, tra tiêu chuẩn, tác vụ nhỏ. Không cần lập trình. |
| B | **LLM sinh mã điều khiển CAD** | LLM viết AutoLISP / C# .NET / Python (pyautocad, COM) rồi chạy trong AutoCAD; qua MCP server | Dùng được, cần kiểm soát | Tự động hoá tác vụ lặp lại; người dùng nói tiếng Việt, AI viết script. |
| C | **LLM → DSL → validator → compiler** *(khuyến nghị)* | LLM xuất JSON theo schema cố định; luật hình học và luật nghiệp vụ kiểm tra; trình biên dịch sinh DXF/LISP; lỗi trả về cho LLM sửa | Dùng được ngay, ổn định nhất | Sinh bản vẽ mới cho **một loại bản vẽ cụ thể** (mặt bằng, chi tiết, sơ đồ). |
| D | **Mô hình nền tảng hình học** | Neural CAD, Bernini, CAD-Recode, Text2CAD (sinh B-rep hoặc chuỗi lệnh CAD) | Nghiên cứu hoặc preview, chủ yếu 3D | Theo dõi; thử nghiệm khi có API. |
| E | **AI thị giác cho bản vẽ** | Số hoá bản vẽ giấy/PDF/ảnh thành vector; nhận dạng ký hiệu, kích thước (OCR + phát hiện đối tượng + phân vùng); thẩm tra bản vẽ | Thương mại (Trung Quốc), nghiên cứu nhiều | Chuyển đổi hồ sơ cũ, kiểm tra lỗi, bóc tách khối lượng. |

**Vì sao hướng C thắng hiện nay:** LLM giỏi hiểu yêu cầu và bố cục, nhưng kém ở số học hình học chính xác. Tách "ý đồ" (LLM) ra khỏi "hình học" (code xác định) giúp kết quả **tái lập được, kiểm tra được và đúng tiêu chuẩn layer/kiểu kích thước**. Đây cũng là bài học chung của CAD-Recode, CADCodeVerify và Zoo.

---

## 4. Công nghệ để tạo một toolkit

### 4.1 Kiến trúc tham chiếu

```
 Người dùng (tiếng Việt / phác thảo / PDF cũ)
          │
          ▼
 ┌──────────────────┐  RAG: TCVN/QCVN, tiêu chuẩn CAD công ty, thư viện block
 │ 1. Tầng hiểu ý   │◄── (vector DB)
 │  LLM / VLM       │
 └────────┬─────────┘
          │ JSON theo schema (structured output)
          ▼
 ┌──────────────────┐   lỗi (văn bản) ──► quay lại bước 1 (tự sửa, tối đa N vòng)
 │ 2. Validator     │
 │ hình học + luật  │
 └────────┬─────────┘
          │ spec hợp lệ
          ▼
 ┌──────────────────┐
 │ 3. Compiler      │──► DXF (ezdxf) ──► DWG (ODA File Converter / AutoCAD)
 │                  │──► AutoLISP / .NET ──► vẽ trực tiếp trong AutoCAD
 │                  │──► APS Design Automation (AutoCAD chạy headless trên cloud)
 └────────┬─────────┘
          ▼
 ┌──────────────────┐
 │ 4. Kiểm tra cuối │  render PNG → VLM soát lỗi trực quan + kỹ sư duyệt
 └──────────────────┘
          ▲
 MCP server bọc các bước trên → dùng được từ Claude Desktop, Claude Code, Autodesk Assistant...
```

### 4.2 Bảng công nghệ

| Tầng | Lựa chọn | Ghi chú |
|---|---|---|
| **LLM** | Claude (Opus/Sonnet), GPT, Gemini; chạy nội bộ: Qwen, DeepSeek, Llama | Bản vẽ là tài sản mật: cân nhắc mô hình chạy on-premise hoặc gói API có chính sách không lưu dữ liệu. Bắt buộc dùng **structured output (JSON Schema)**. |
| **VLM (đọc ảnh/bản vẽ)** | Claude, GPT, Qwen-VL | Đọc phác thảo tay, soát lỗi bản render. |
| **Điều phối** | Python; Anthropic/OpenAI SDK; LangGraph (tuỳ chọn) | Vòng "sinh → kiểm tra → sửa". |
| **Giao thức** | **MCP** | Một server dùng được cho nhiều ứng dụng AI. |
| **Đọc/ghi DXF** | **ezdxf** (Python, MIT) | Chạy trên mọi hệ điều hành, không cần license AutoCAD. |
| **DWG** | ODA File Converter / ODA Teigha SDK (có phí), RealDWG (Autodesk) | Chuyển DXF ↔ DWG. |
| **Điều khiển AutoCAD** | AutoLISP/Visual LISP; **AutoCAD .NET API (C#)**; ObjectARX (C++); COM qua pyautocad/pywin32; AutoCAD LT 2024+ đã hỗ trợ AutoLISP | .NET phù hợp sản phẩm lâu dài; LISP phù hợp triển khai nhanh. |
| **Cloud headless** | **Autodesk Platform Services – Design Automation API for AutoCAD** | Chạy AutoCAD trên server để xử lý hàng loạt. |
| **Hình học/luật** | shapely, numpy; bộ luật tự viết (khoảng cách, diện tích, va chạm) | Đưa quy chuẩn thành code kiểm tra được. |
| **Thị giác** | PaddleOCR / Tesseract; YOLO/RT-DETR (ký hiệu); SAM (phân vùng) | Hướng E: số hoá và thẩm tra. |
| **Tri thức (RAG)** | pgvector / Qdrant + tài liệu TCVN, QCVN, sổ tay CAD công ty | Giúp AI tuân thủ tiêu chuẩn Việt Nam. |
| **Đánh giá** | Bộ test gồm 50–200 yêu cầu mẫu kèm luật chấm tự động | Đo tỉ lệ đạt ngay vòng đầu, số vòng sửa, thời gian kỹ sư chỉnh. |

### 4.3 Prototype đã xây (trong thư mục này)

```
ai_autocad_toolkit/
├── mcp_server.py            # MCP server: 5 tool cho Claude Desktop / Claude Code (xem README.md)
├── cli.py                   # điểm chạy: --spec (không AI) hoặc --prompt (có AI)
├── toolkit/
│   ├── spec_schema.py       # DSL/JSON Schema của bản vẽ + chuẩn layer
│   ├── llm_planner.py       # Claude → JSON, vòng tự sửa theo lỗi của validator
│   ├── validator.py         # luật: chồng phòng, kích thước tối thiểu, cửa ngoài tường, phòng không có cửa...
│   ├── dxf_writer.py        # biên dịch → DXF: tường 2 nét có hatch, cửa đi, cửa sổ, tên + diện tích, kích thước
│   └── lisp_writer.py       # biên dịch → AutoLISP (lệnh AIPLAN) để vẽ trong AutoCAD đang mở
├── examples/nha_pho_5x12.json
└── out/                     # nha_pho.dxf / .lsp / .png (kết quả chạy thử)
```

**Đã kiểm tra:**
- Chạy với spec mẫu nhà phố 5×12 m: sinh được DXF (mở bằng AutoCAD/LT/BricsCAD/ZWCAD), file LISP với số ngoặc cân bằng, và ảnh xem trước PNG.
- Validator bắt đúng 5/5 lỗi cố ý cài vào (phòng chồng nhau, cửa vượt tường, cửa quá rộng, phòng quá nhỏ, phòng không có cửa).

**Chưa kiểm tra:**
- Nhánh `--prompt` (gọi Claude thật), vì máy này chưa có API key.
- Việc chạy lệnh AIPLAN trong AutoCAD thật, vì máy này là Linux.

**Cách chạy:**
```bash
pip install "ai-autocad-toolkit[agent] @ git+https://github.com/NMinh-123/ai-autocad-toolkit.git"
ai-autocad draw --spec ai_autocad_examples/nha_pho_5x12.json --out out/nha_pho
ai-autocad draw --prompt "Nhà phố 5x12m, tầng 1 gồm gara, phòng khách, bếp, WC, cầu thang" --out out/nha_ai
```

**Mở rộng prototype thành sản phẩm:**
1. Thêm loại đối tượng vào DSL: cột, cầu thang, trục, block thiết bị, khung tên.
2. *(Đã làm)* **MCP server** `mcp_server.py`: AI phía client tự soạn spec, server kiểm tra, biên dịch và render. Đã chạy thử đủ 5 tool qua stdio bằng MCP client thật.
3. Viết lại `lisp_writer` thành plugin .NET để chèn block chuẩn của công ty.
4. Thêm bước VLM soát ảnh render.
5. Xây bộ đánh giá.

---

## 5. Cách ứng dụng

### 5.1 Use case theo ngành (xếp theo mức sẵn sàng)

| Ngành | Use case | Hướng | Sẵn sàng |
|---|---|---|---|
| Mọi ngành | Hỏi lệnh, viết LISP/macro nhanh, đổi layer/khung tên hàng loạt, kiểm tra tiêu chuẩn CAD | A, B | ★★★ ngay |
| Kiến trúc | Mặt bằng điển hình, phương án bố trí từ mô tả; mặt bằng căn hộ lặp lại | C | ★★☆ |
| Kết cấu | Bản vẽ chi tiết chuẩn (móng, dầm, cột) từ bảng tính: Excel → DSL → DWG | C (gần như không cần LLM) | ★★★ |
| Điện / MEP | Sơ đồ nguyên lý, sơ đồ một sợi, bố trí đèn/ổ cắm theo luật (theo cách Augmenta làm) | C + tối ưu | ★★☆ |
| Công nghiệp / nước | P&ID, sơ đồ công nghệ (các MCP server hiện có đã nhắm tới) | B, C | ★★☆ |
| Hạ tầng / Civil | Trắc dọc, trắc ngang từ dữ liệu khảo sát | C + Civil 3D API | ★★☆ |
| Hồ sơ cũ | Số hoá bản vẽ giấy/PDF thành DWG; bóc tách khối lượng | E | ★☆☆–★★☆ |
| Thẩm tra | Soát lỗi kích thước, va chạm, quy chuẩn PCCC/lối thoát nạn (như Thâm Quyến) | E + luật | ★☆☆ |

### 5.2 Quy trình làm việc đề xuất cho kỹ sư

1. Mô tả yêu cầu bằng tiếng Việt, kèm phác thảo hoặc ảnh nếu có.
2. AI trả về **bảng thông số (spec) để duyệt**, chưa ra bản vẽ ngay. Kỹ sư sửa con số nếu cần, vì sửa ở đây rẻ hơn sửa trên bản vẽ.
3. Toolkit sinh DWG đúng template công ty.
4. Kỹ sư hoàn thiện và ký duyệt. **Trách nhiệm pháp lý vẫn thuộc về người ký.**
5. Lưu cặp *(yêu cầu → spec đã duyệt)* làm dữ liệu để cải thiện prompt, bộ luật và fine-tune về sau.

### 5.3 Lộ trình triển khai

| Giai đoạn | Thời gian | Việc làm | Đầu ra |
|---|---|---|---|
| 0. Làm quen | 2–4 tuần | Bật Autodesk Assistant hoặc dùng Claude/GPT để viết LISP; thử một MCP server mã nguồn mở | Danh sách 10 tác vụ tốn giờ nhất |
| 1. Thí điểm | 1–3 tháng | Chọn **một** loại bản vẽ; viết DSL, validator, compiler (dựa trên prototype); bộ đánh giá 50 mẫu | Đo % giờ công tiết kiệm được |
| 2. Tích hợp | 3–6 tháng | MCP server nội bộ, plugin .NET, RAG theo TCVN/QCVN, LLM on-premise nếu cần bảo mật | Công cụ dùng hằng ngày cho 1 phòng ban |
| 3. Mở rộng | 6–12 tháng | Thêm loại bản vẽ, hướng E (số hoá, thẩm tra), fine-tune bằng dữ liệu đã duyệt | Nền tảng AI-CAD nội bộ |

**Nhân lực tối thiểu cho thí điểm:** 1 kỹ sư CAD giỏi nghiệp vụ, đồng thời viết luật; 1 lập trình viên Python/.NET.

---

## 6. Rủi ro và giới hạn

- **Sai hình học hoặc sai quy chuẩn:** LLM có thể bịa. Validator bắt buộc và kỹ sư phải duyệt; không dùng kết quả cho hồ sơ pháp lý nếu chưa kiểm tra.
- **Bảo mật bản vẽ:** hợp đồng thường cấm đưa bản vẽ ra ngoài. Cần chọn API có chính sách dữ liệu phù hợp hoặc chạy LLM nội bộ.
- **License:** đọc/ghi DWG cần ODA hoặc RealDWG; Design Automation API tính phí theo lượt xử lý; AutoLISP trên bản LT cần LT 2024 trở lên.
- **Độ chín của công cụ:** một số tính năng Autodesk Assistant mới ở mức Tech Preview, khác nhau theo khu vực; MCP server cộng đồng chất lượng không đồng đều và một số không còn được bảo trì.
- **Số liệu thị trường** (ví dụ "giảm 90% chỉnh sửa", "300 doanh nghiệp") lấy từ báo chí và báo cáo thị trường, chưa được kiểm chứng độc lập.

---

## 7. Nguồn tham khảo

- Autodesk – [Agentic AI với AutoCAD và Autodesk Assistant](https://www.autodesk.com/blogs/autocad/looking-to-the-future-of-agentic-ai-with-autocad-and-autodesk-assistant/) · [Autodesk Assistant](https://www.autodesk.com/solutions/autodesk-ai/autodesk-assistant) · [Tính năng AutoCAD 2026](https://www.autodesk.com/products/autocad/features)
- Autodesk – [Neural CAD](https://www.autodesk.com/design-make/articles/neural-cad) · [Autodesk Research: Neural CAD](https://www.research.autodesk.com/?p=7395) · [Project Bernini](https://www.research.autodesk.com/?p=5064) · [AEC Magazine: Autodesk's journey to AI](https://aecmag.com/cad/autodesks-journey-to-ai)
- Zoo – [Text-to-CAD docs](https://zoo.dev/docs/developer-tools/tutorials/text-to-cad) · [Giới thiệu Zoo](https://docs.zoo.dev/blog/introducing-zoo)
- Siemens – [NX AI / Design Copilot](https://www.siemens.com/de-ch/products/designcenter/nx-cad-software/ai/) · [Bản phát hành NX hè 2025](https://news.siemens.com/de-ch/siemens-designcenter-nx-summer-2025/)
- Augmenta – [SiliconANGLE](https://siliconangle.com/2025/08/15/michigan-elementary-school-kicking-off-new-era-generative-design/) · [ENR](https://www.enr.com/articles/62433-augmenta-ai-helps-organize-electrical-work-on-school-jobs)
- Trung Quốc – [36Kr Japan: Pinlan AI CAD](https://36kr.jp/484595/) · [RIBA Journal: Lessons from China](https://www.ribaj.com/intelligence/how-architects-clients-are-using-ai-china-hong-kong/)
- Nhật Bản – [EurekAlert: JAIST](https://www.eurekalert.org/news-releases/1121738)
- MCP cho AutoCAD – [puran-water/autocad-mcp](https://github.com/puran-water/autocad-mcp) · [ahmetcemkaraca/AutoCAD_MCP](https://github.com/ahmetcemkaraca/AutoCAD_MCP) · [Snyk: 9 MCP servers for CAD](https://snyk.io/articles/9-mcp-servers-for-computer-aided-drafting-cad-with-ai)
- Nghiên cứu – [Text2CAD-Bench](https://arxiv.org/html/2605.18430v1) · [STEP-LLM](https://arxiv.org/html/2601.12641) · [FutureCAD](https://arxiv.org/html/2603.11831v1) · [EvoCAD](https://arxiv.org/pdf/2510.11631) · [Text → CAD sequence (Transformer LLM)](https://arxiv.org/html/2505.19490v1)
