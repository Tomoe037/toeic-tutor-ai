# TOEIC Tutor AI

TOEIC Tutor AI là trợ lý học ngữ pháp, từ vựng và TOEIC Listening & Reading cho người học tiếng Anh từ cơ bản. Ứng dụng giải thích bằng tiếng Việt và đưa người học đến đoạn tài liệu làm căn cứ cho câu trả lời.

![TOEIC Tutor AI ở chế độ Tra cứu tài liệu, với câu hỏi WHY trong Part 2 và panel mở trang 1 của tài liệu PDF](docs/toeic-tutor-ai.png)

*Ảnh demo V1 chụp trên bản sao phát hành ở chế độ Tra cứu tài liệu.*

## Bài toán và chức năng

Các tài liệu học thường nằm rải rác trong nhiều tệp. TOEIC Tutor AI tìm các đoạn liên quan, giải thích nội dung và cho người học mở nguồn để kiểm chứng ngay trong hội thoại.

- **Hỏi đáp AI** bằng tiếng Việt hoặc tiếng Anh. Hỏi về từ loại, cấu trúc câu, cách dùng từ, lỗi sai hoặc chiến lược làm TOEIC Part 1–7.
- **Giải thích bài tập** khi có đủ đề, các lựa chọn và nội dung đọc hoặc bản chép lời cần thiết. Ví dụ minh họa được giải thích bằng tiếng Việt.
- **Tra cứu tài liệu** với TF-IDF cục bộ. Mỗi nguồn hiển thị tên tệp, đoạn trích và số trang đối với PDF.
- **Kho học tập** nhận PDF có lớp văn bản, TXT và Markdown trong mục **Thêm tài liệu** ở cuối sidebar. Tên tệp gốc xuất hiện trong **Chi tiết nguồn** khi đọc đoạn trích.
- **Hội thoại theo phiên** với câu hỏi gợi ý, lịch sử và nút mở cuộc hội thoại mới.

## Kiến trúc và luồng dữ liệu

Công nghệ gồm Python, Streamlit, pypdf, TF-IDF với cosine similarity, Vilao AI qua API tương thích OpenAI và unittest.

~~~mermaid
flowchart LR
    D["PDF · TXT · Markdown"] --> P["Đọc và chia đoạn"]
    P --> T["Chỉ mục TF-IDF"]
    Q["Câu hỏi"] --> R["Lấy tối đa 3 đoạn"]
    T --> R
    R -->|Tra cứu| S["Đoạn trích và nguồn"]
    R -->|Hỏi đáp AI| C["Prompt có nhãn nguồn"]
    C --> L["Vilao · gpt-4o-mini"]
    L --> V["Kiểm tra nhãn trích dẫn"]
    V --> A["Câu trả lời và nguồn mở rộng"]
~~~

PDF được chia theo trang để giữ vị trí nguồn. Ứng dụng bỏ qua API khi truy xuất không có kết quả. Ở chế độ **Hỏi đáp AI**, câu hỏi và tối đa ba đoạn truy xuất được gửi đến Vilao. Câu trả lời phải có nhãn trích dẫn thuộc đúng tập đoạn đã gửi. Các đoạn liên quan vẫn mở được khi API gặp lỗi hoặc thiếu căn cứ trả lời.

## Cấu trúc thư mục

| Đường dẫn | Nội dung |
|---|---|
| app.py, styles.css, .streamlit/config.toml | Chatbot, quản lý tài liệu và giao diện responsive |
| retriever.py | Đọc tài liệu, chia đoạn và truy xuất TF-IDF |
| rag.py | Prompt học tập, điều phối RAG và kiểm tra nhãn nguồn |
| llm.py | Cấu hình Vilao, gọi Chat Completions, timeout và retry |
| ask.py | Tra cứu hoặc hỏi đáp từ terminal |
| data/ | Chín tài liệu mặc định bằng PDF, TXT và Markdown |
| docs/ | Ảnh chụp giao diện |
| evaluation/ | Câu hỏi, kết quả trước và sau tối ưu, phản hồi Vilao và báo cáo chấm |
| tests/ | Kiểm thử truy xuất, LLM và tương tác Streamlit |

## Cài đặt và chạy trên Windows

Mở PowerShell ở thư mục chứa `app.py`. Bản V1 đã được kiểm thử với Python 3.13.7 trên Windows. Nếu đã có `.venv`, lệnh dưới đây sẽ dùng lại môi trường đó.

~~~powershell
if (-not (Test-Path .\.venv\Scripts\python.exe)) { py -3 -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -X utf8 -m streamlit run app.py
~~~

Mở `http://localhost:8501` hoặc địa chỉ được in trên terminal. Chọn **Tra cứu tài liệu** để dùng ngay với bộ mẫu.

Để bật hỏi đáp trên máy cục bộ, điền khóa Vilao vào `VILAO_API_KEY` trong `.env`. Các biến cấu hình dùng cho V1 như sau.

~~~dotenv
LLM_PROVIDER=vilao
VILAO_BASE_URL=https://api.vilao.ai/v1
VILAO_MODEL=gpt-4o-mini
VILAO_API_KEY=
~~~

Ứng dụng gửi POST /v1/chat/completions với xác thực Bearer. .gitignore loại trừ .env, các bản .env cụ thể theo môi trường, Streamlit secrets và tệp không thuộc bộ mẫu trong data/. Kho tài liệu tải qua giao diện nằm trong phiên Streamlit. Chế độ **Tra cứu tài liệu** xử lý tại chỗ, còn chế độ **Hỏi đáp AI** gửi các đoạn tìm được đến Vilao.

Khi cấu hình môi trường triển khai, dùng `app.py` làm điểm vào và `requirements.txt` làm danh sách phụ thuộc. Khai báo `VILAO_API_KEY` qua kho bí mật hoặc biến môi trường của máy chạy. `LLM_PROVIDER`, `VILAO_BASE_URL` và `VILAO_MODEL` có thể lấy giá trị mặc định như trên.

Có thể chạy thử bằng terminal.

~~~powershell
.\.venv\Scripts\python.exe ask.py "Phân biệt hard và hardly như thế nào?" --retrieve-only
.\.venv\Scripts\python.exe ask.py "Cách làm câu hỏi WHY trong TOEIC Part 2?"
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
~~~

## Bộ mẫu V1 và kiểm thử

Kho mặc định V1 gồm **9 tài liệu với 98 đoạn**. Bốn tệp mẫu gốc là `01-tu-loai.md`, `02-ngu-phap.md`, `03-tu-vung.txt` và `04-toeic-parts.pdf`. Năm tệp bổ sung là `05-ngu-phap-toeic.md`, `06-tu-vung-toeic.md`, `07-listening-toeic.md`, `08-reading-toeic.md` và `09-cac-tu-de-nham.txt`. Nội dung bao phủ từ loại, ngữ pháp, từ vựng và chiến lược TOEIC Part 1–7.

| Câu hỏi mẫu | Kiến thức và nguồn mong đợi |
|---|---|
| Phân biệt hard và hardly như thế nào? | Sắc thái nỗ lực và nghĩa gần như phủ định trong 03-tu-vung.txt |
| When should I use the present perfect? | Cách dùng hiện tại hoàn thành trong 02-ngu-phap.md |
| Làm sao nhận biết vị trí cần điền tính từ? | Đọc chức năng của từ trong cụm ở 01-tu-loai.md |
| Cách làm câu hỏi WHY trong TOEIC Part 2? | Mục 5 của `07-listening-toeic.md` và `04-toeic-parts.pdf`, trang 1 |

### Kết quả kiểm thử V1

| Phạm vi | Kết quả |
| --- | --- |
| Bản sao chuẩn bị cho GitHub · Bước 2 | AppTest nạp đủ **9 tài liệu, 98 đoạn** từ danh sách tệp phát hành. **42/42 unit test** đạt, gồm các ca timeout, retry và lỗi API dùng phản hồi giả lập. **0 POST Vilao**. [Trạng thái Bước 2](PROJECT_STATUS.md) |
| Retrieval offline · Bộ 12 câu | **6/8** câu có đáp án đủ căn cứ ngay hạng 1 và **8/8** đủ căn cứ trong top 3. Cả bốn câu thiếu dữ kiện có đoạn trùng từ khóa. [Báo cáo bộ 12 câu](evaluation/demo-report.md) |
| Vilao thật · Bước 1 | **2/2 ca PASS**, 2 POST, 0 retry. D03 trả lời đúng và mở nguồn hạng 2 của đúng lượt hỏi. D11 báo không đủ thông tin về người phụ trách và số phòng. [Báo cáo Vilao trên giao diện V1](evaluation/v1-live-check.md) |

[Báo cáo 29 câu](evaluation/report.md) ghi số liệu trên bộ tài liệu trước khi mở rộng. [Báo cáo UX](evaluation/v1-ux-report.md) lưu ảnh trước và sau cùng kết quả kiểm thử giao diện giả lập.

### Các giới hạn

- TF-IDF dựa trên từ khóa nên có thể bỏ sót câu hỏi diễn đạt bằng từ đồng nghĩa. Việc kiểm tra nhãn đảm bảo nó trỏ tới một đoạn đã truy xuất. Độ phù hợp của lập luận vẫn cần đối chiếu với đoạn trích.
- Mỗi câu hỏi được truy xuất độc lập. Lịch sử hội thoại và tệp tải lên chỉ tồn tại trong phiên làm việc.
- PDF cần lớp văn bản. Với câu nghe, người học cần cung cấp bản chép lời hoặc tài liệu cần thiết để giải thích một đáp án.
- Bộ mẫu phục vụ học tập và demo, với phạm vi kiến thức cơ bản. Chất lượng và độ trễ của phần trả lời AI phụ thuộc vào Vilao.

### Tham khảo

- [ETS · TOEIC Listening and Reading test format](https://www.ets.org/toeic/about/listening-reading.html)
- [Cambridge English Grammar Today · Hard or hardly](https://dictionary.cambridge.org/grammar/british-grammar/hard-or-hardly) và [Because or because of](https://dictionary.cambridge.org/us/grammar/british-grammar/word-patterns-because-or-because-of)
- [British Council · Present perfect](https://learnenglish.britishcouncil.org/free-resources/grammar/english-grammar-reference/present-perfect), [Passives](https://learnenglish.britishcouncil.org/free-resources/grammar/b1-b2/passives) và [Relative clauses](https://learnenglish.britishcouncil.org/free-resources/grammar/english-grammar-reference/relative-pronouns-relative-clauses)
- Notebook tham khảo từ [OpenAI Cookbook](https://developers.openai.com/cookbook/examples/file_search_responses) được lưu kèm [giấy phép MIT](reference/LICENSE).
