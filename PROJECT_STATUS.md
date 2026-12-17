# Trạng thái TOEIC Tutor AI

## V1 · Trình tự thực hiện

| Bước | Trạng thái | Kết quả và việc còn lại |
| --- | --- | --- |
| 1. Vilao live | **Hoàn thành** · 16/12/2026 | Hai ca Hỏi đáp AI trên 9 tài liệu mặc định đều PASS. Đã xác minh mở trích dẫn hạng 2 đúng lượt và từ chối khi thiếu căn cứ. 2 POST, 0 retry. Không có trở ngại cho hai ca. [Báo cáo Bước 1](evaluation/v1-live-check.md) |
| 2. GitHub | **Chuẩn bị cục bộ hoàn thành** · 16/12/2026 | Bản sao sạch nạp đủ 9 tài liệu và đạt 42/42 unit test. Đã xác minh danh sách bằng Git index tạm. Thư mục dự án chưa có metadata Git. Chưa commit, push hoặc deploy. [Kết quả và hướng dẫn](README.md) |
| 3. Deploy | Chờ yêu cầu | Chưa xác minh bản triển khai. |
| 4. V2 | Chờ yêu cầu | Chưa bắt đầu nâng cấp V2. |

## Phạm vi đã kiểm tra ở Bước 1

- **Offline.** Luồng nạp mặc định có 9 tài liệu, 98 đoạn. D03 có đoạn đủ bằng chứng ở hạng 2. D11 có đoạn trùng từ khóa ở hạng 1 và thiếu hai dữ kiện được hỏi. [Báo cáo offline 12 câu](evaluation/demo-report.md)
- **API thật.** D03 và D11 trả HTTP 200 từ Vilao `gpt-4o-mini`. Trên Chrome desktop, D03 trả lời đúng và mở đúng mục 9 của tệp từ vựng. D11 từ chối suy đoán. [Chi tiết kết quả và nguồn đã mở](evaluation/v1-live-check.md)
- **Giả lập.** Bước 1 không sử dụng phản hồi giả lập. Phạm vi kết quả live giới hạn ở hai ca trên.

## Phạm vi đã kiểm tra ở Bước 2

- **Tệp phát hành.** Danh sách kiểm tra có **47 tệp**. `data/` có đúng 9 tài liệu mẫu. Git giữ `.env.example` và bỏ qua `.env`, biến thể `.env.*`, Streamlit secrets, môi trường ảo, cache và tài liệu khác trong `data/`. Kiểm tra bản sao không phát hiện khóa trùng cấu hình cục bộ hoặc mẫu token phổ biến.
- **Bản sao sạch.** Xuất tệp từ index của repo tạm bằng `git checkout-index`, rồi dùng Python 3.13.7 từ `.venv` hiện có. AppTest nạp **9 tài liệu, 98 đoạn**. Bộ **42/42 unit test** đạt. Kiểm tra API trong unit test dùng phản hồi giả lập. Bộ 12 câu retrieval offline đạt 6/8 hạng 1 và 8/8 trong top 3 ở nhóm có đáp án.
- **Demo và báo cáo.** Chụp [ảnh Tra cứu tài liệu](docs/toeic-tutor-ai.png) trên Chrome từ bản sao sạch, mở nguồn PDF ở trang 1. Bước 2 chặn mạng ngoài trong vòng chạy ứng dụng và kiểm thử, ghi nhận **0 POST Vilao**. [README](README.md) liên kết riêng với [kết quả Vilao thật của Bước 1](evaluation/v1-live-check.md).
- **Tệp cập nhật.** `.gitignore`, `README.md`, `PROJECT_STATUS.md`, `docs/toeic-tutor-ai.png`, `evaluation/v1-report.md` và `evaluation/demo-initial.json`. Hai tệp báo cáo cũ được bỏ đường dẫn cục bộ đã lỗi thời. Số liệu đánh giá cũ được giữ lại.
- **Còn vướng.** Thư mục dự án hiện thiếu metadata Git. Cần khởi tạo hoặc gắn repo GitHub và đối chiếu danh sách trước lần công bố đầu tiên. Đợt này dừng ở bản chuẩn bị cục bộ.

## V1.1 · Tải tài liệu trên nhánh `fix/v1-upload`

### Tái hiện trước khi sửa

Các tệp thử tạo ngoài `data/` và tải qua Chrome trong chế độ **Tra cứu tài liệu**. Mã lớp chỉ có trong từng tệp thử. Demo công khai chạy bản trước sửa.

| Tệp thử | Local trước sửa | Demo trước sửa |
| --- | --- | --- |
| `orchid.txt`, mã `ORCHID-27` | PUT 204 trong 9 ms. Mở đúng đoạn. | PUT 204 trong 224 ms. Mở đúng đoạn. |
| `cedar.md`, mã `CEDAR-18` | PUT 204 trong 3 ms. Mở đúng đoạn. | PUT 204 trong 795 ms. Mở đúng đoạn. |
| `maple.pdf`, mã `MAPLE-42` | PUT 204 trong 2 ms. Mở đúng tệp và đúng trang 2. | PUT 204 trong 248 ms. Mở đúng tệp và đúng trang 2. |
| `bramble.pdf`, 53.801.365 byte, mã `BRAMBLE-91` | PUT 204 trong 269 ms, bộ đọc PDF mất 25,3 ms và lượt dựng chỉ mục mất 15,3 ms. Mở đúng trang 2. | Chưa thử tệp lớn online. |

Tệp Bramble có hai trang và một phần đính kèm tổng hợp để đạt dung lượng gần ca báo lỗi. Tệp này đo được đường truyền và luồng đọc cơ bản, còn tải xử lý PDF thực tế phụ thuộc cấu trúc trang, hình ảnh và nội dung. Chưa tái hiện vòng quay kéo dài của PDF gốc 53,8 MB. Chưa có tệp gốc hoặc quyền xem log Render, nên chưa xác định được sự cố gốc nằm ở upload, đọc PDF hay dựng chỉ mục.

### Nguyên nhân cục bộ đã xác minh và phần sửa

- Trước sửa, app nạp lại tài liệu mặc định và dựng lại TF-IDF qua các lượt chạy lại, kể cả khi đổi chế độ hoặc gửi câu hỏi. Trình đo đếm 99 lượt đọc tệp mặc định và 10 lượt dựng chỉ mục trong phiên thử trước sửa.
- Bản sửa giữ kho mặc định, kết quả đọc tệp và chỉ mục theo phiên. Chỉ dựng lại chỉ mục khi tập tệp hợp lệ thay đổi. Phiên sau sửa đọc 9 tệp mặc định và dựng 5 lần, gồm chỉ mục ban đầu và một lần cho mỗi tệp hợp lệ thêm vào. Hai PDF lỗi không kích hoạt dựng lại.
- Vòng quay gốc của trình tải báo giai đoạn truyền dữ liệu. Sau khi máy chủ nhận tệp, app hiển thị **Đang đọc**, **Đang cập nhật chỉ mục** rồi **Sẵn sàng tra cứu** sau khi chỉ mục nhận đoạn mới. Lỗi PDF thiếu lớp văn bản, tệp hỏng và TXT/Markdown sai mã hóa có hướng xử lý riêng. Giới hạn upload và cấu hình bảo mật giữ nguyên.
- Sửa `app.py`, `retriever.py` và `tests/test_app.py`. Khâu đọc PDF chuyển sang trích xuất theo từng trang để tránh giữ toàn bộ văn bản thô các trang cùng lúc.

### Xác minh bản sửa và kiểm tra lại trên Render

- **Local qua Chrome.** Tra cứu và bấm mở đúng nguồn cho cả bốn tệp hợp lệ. Hai PDF mở đúng mã lớp ở trang 2. PDF không có lớp chữ và PDF hỏng hiện đúng cảnh báo, tệp Orchid đã nạp vẫn tra cứu được. Một phiên thử đặt giới hạn 1 MB từ chối tệp lớn tại trình duyệt mà không gửi PUT.
- **Trạng thái.** Quan sát đủ ba thông báo phía server theo thứ tự trên Chrome. Phiên riêng kéo dài có kiểm soát bước đọc và bước lập chỉ mục để quan sát chuyển trạng thái. Phép đo hiệu năng dùng phiên chạy bình thường.
- **Offline.** AppTest nạp đủ **9 tài liệu, 98 đoạn**. **44/44 unit test đạt**. Retrieval đạt 6/8 ca đủ bằng chứng ở hạng 1 và 8/8 ca đủ bằng chứng trong top 3. Các unit test API dùng mock. Cả đợt có **0 POST Vilao**.
- **Sau khi triển khai.** Lặp lại ba tệp nhỏ và tệp PDF gây lỗi nếu có thể dùng hợp lệ. Trong DevTools Network, xem mã và thời gian PUT tới `/_stcore/upload_file/…`, rồi đối chiếu trạng thái trên app. Ghi mốc giờ để đối chiếu với lỗi đọc PDF, log tiến trình, mức RAM/CPU hoặc lần khởi động lại trên Render khi có quyền. Bấm nguồn và kiểm tra đúng tệp, trang 2, đoạn gốc. Dừng V1.1 ở nhánh sửa lỗi, chưa merge hay deploy.

~~~powershell
Set-Location -LiteralPath 'D:\TOEIC-Tutor-AI'
.\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -s tests -v
~~~

## Panel Nguồn trích dẫn · kiểm thử cục bộ

- Trong chế độ **Tra cứu tài liệu**, truy vấn `used to / be used to / get used to` mở mục đúng ở hạng 1 từ `11-ngu-phap-mo-rong-toeic.md`. Chrome ở 1440 px và 390 px đều hiển thị ba dòng xem trước. Mở **Xem đoạn gốc** hiện toàn bộ đoạn, gồm cả bài thử về Mina, đúng một lần. Thu gọn hiển thị lại phần xem trước. Tên tệp kỹ thuật nằm trong **Chi tiết nguồn**.
- Bấm `[S1]` ở lượt *Hard và hardly* rồi bấm lại `[S1]` ở lượt *Used to* đều mở đúng đoạn của từng lượt. Nguồn PDF của câu hỏi WHY hiển thị trang 1.
- **45/45 unit test đạt**. Ba test đã trượt trước thay đổi vì phụ thuộc vào kho 9 tệp hoặc thứ hạng cụ thể của kho cũ. Các xác nhận này hiện kiểm tra trực tiếp việc giữ chỉ mục hoặc dùng bộ nguồn cố định cho ca trích dẫn giả lập. Phần minh họa trên trình duyệt chỉ dùng retrieval, với **0 POST Vilao**.
- Kho kiểm thử local có 15 tệp và 168 đoạn. Tài liệu chứa mục *Used to* đã có sẵn tại máy và đang nằm ngoài danh sách Git của bộ mẫu. Luồng retrieval, nội dung tài liệu và tải tệp giữ nguyên.


## Danh sách kết quả Tìm trong tài liệu

- Bộ chọn chế độ hiển thị **Giải thích bằng AI** và **Tìm trong tài liệu**. Khi tìm kiếm, mỗi kết quả hiển thị tên mục, tên tài liệu, trang nếu có và đoạn xem trước. Bấm kết quả sẽ mở nguồn của đúng lượt trong panel hiện có, với tùy chọn **Xem đoạn gốc**.
- Truy vấn `hard / hardly` trả ba đoạn. Hai mục đầu là *Hard và hardly* trong *Các từ và cấu trúc dễ nhầm trong TOEIC* và *Phân biệt hard và hardly* trong *Từ vựng TOEIC theo chủ đề*. Mục thứ ba về lịch hẹn và sự kiện trong tài liệu thứ hai, mức liên quan thấp hơn. Cả ba đến từ tệp TXT.
- Chrome local ở 1440 px và 390 px hiển thị đủ thông tin, không tràn ngang. Đã bấm lần lượt cả ba kết quả ở mỗi kích thước và mở toàn văn đúng đoạn. **0 POST Vilao**, **46/46 unit test đạt**.

## Đánh giá chất lượng gia sư · 16/12/2026

- Đã chạy sáu tình huống qua AppTest trước và sau sửa, thêm hai tình huống mới. Vilao trả HTTP 423 cho cả 18 POST. Phản hồi lần hai có từ `billing`. Chưa xác minh chất lượng lời giải, chấm bài hoặc cách xử lý suy luận sai bằng model thật.
- Ứng dụng nhận biết trường hợp thiếu trang 87, yêu cầu bổ sung đúng trang, không gắn nguồn và dùng 0 POST. Đã cập nhật prompt, lịch sử hội thoại và cách chọn nguồn cho câu nối tiếp, transcript Part 2 và yêu cầu theo trang.
- Bản cuối đạt **49/49 unit test**. Kiểm tra offline xác nhận nguồn WHY, ngữ cảnh liên từ và giới từ ở lượt luyện tiếp. Tra cứu *hard / hardly* trả 3 đoạn, **0 POST**. [Bảng đánh giá, giới hạn và nhật ký](evaluation/tutor-report.md)


## V1.2 · Đính kèm và chấm bài Reading · 16/12/2026

- Nhánh `fix/v1-upload`. Đã triển khai đính kèm PDF, JPG, JPEG, PNG trong chat, xem và sửa OCR, xác nhận từng lựa chọn, giải đề hoặc chấm bài. Tách bài khỏi kho 15 tài liệu / 168 đoạn, giữ lịch sử và panel nguồn theo lượt. Không merge hoặc deploy.
- **Offline** đạt 61/61 test gồm 49 test cũ và 12 test mới. Trên 9 tệp tự biên soạn, 6 trang OCR có 2 lỗi / 168 từ (WER 1,19%), 6 trang chữ có 0 lỗi / 186 từ. Đúng 20/20 số câu, 18/20 câu khớp đề và đủ bốn lựa chọn. Ảnh khoanh và ảnh có nét đè làm mất nhãn B. AppTest với OCR thật đã sửa dòng, xác nhận và chấm theo khóa chuẩn, 1 đúng và 1 sai. Tra cứu độc lập có kết quả, 0 POST.
- **Giả lập** đã kiểm tra đề xuất AI, khớp nguồn từng trang, ưu tiên khóa chuẩn, từ chối trích dẫn sai và dừng khi gặp HTTP 423.
- **Vilao thật** có 0 POST trong vòng này. Lần gần nhất gặp 423 liên quan billing. Chưa nghiệm thu chất lượng lời giải, phân tích lỗi, bài luyện hoặc tài nguyên trên Render.
- [Báo cáo, cách chạy và giới hạn](evaluation/document-understanding-report.md) · [Số đo từng tệp](evaluation/document-metrics.json). Ưu tiên tiếp theo là khôi phục nhãn lựa chọn bị dấu khoanh che khuất, giữ bước xác nhận thủ công.

## UX đính kèm trong chat sau mốc 61 test · 16/12/2026

- Nhánh `fix/v1-upload`. Đã bỏ công tắc và phần nhập liệu OCR luôn mở. Streamlit 1.68.0 hỗ trợ `chat_input(accept_file=True)` nhưng chỉ chuyển tệp tới Python khi gửi. Nút kẹp giấy dùng `file_uploader` cùng ô nhập trong `st.bottom` để tự đọc tệp trước khi gửi. Thẻ hiển thị tên, dung lượng, trang, trạng thái đọc và nút xóa. Phần **Xem và chỉnh sửa nội dung nhận dạng** mặc định đóng.
- Có thể nhập “Giải hết các câu trong đề”, “Giải câu 11” hoặc “Chấm bài giúp tôi”. Số câu trùng, lựa chọn lặp hoặc thiếu được kiểm tra riêng, tạm bỏ qua mục chưa rõ. Câu không tìm thấy không tự chuyển thành giải toàn đề. Chấm bài vẫn đợi xác nhận lựa chọn.
- Khi AI lỗi, ứng dụng giữ tệp, yêu cầu và kết quả OCR trong phiên để thử lại. Chat thường thử lại ngay tại lượt cũ. Mã lỗi và gợi ý kiểm tra billing chỉ ghi vào log, không hiện nhãn nguồn cho lượt lỗi. Giữ nguyên Tesseract, RAG, chấm điểm, sidebar và cách hiển thị nguồn khi có lời giải.
- **Regression offline** đạt 67/67. Đã cập nhật test cũ phụ thuộc công tắc hoặc yêu cầu hiển thị lỗi kỹ thuật. Thêm 6 test cho thử lại trong chat, thử lại một câu không đọc lại tệp, yêu cầu câu không có rồi xóa tệp, số câu trùng, thiếu phương án và phương án lặp. Các test vẫn kiểm tra số lần retry HTTP giả lập.
- **Chrome local** kiểm tra PDF scan tự biên soạn ở 1440 × 900 và ảnh PNG ở 390 × 844 (giả lập khung nhìn mobile). Nút kẹp giấy 44 px mở bộ chọn tệp, không tràn ngang. Đã mở và đóng phần OCR, gửi “Giải câu 11”, thử lại và xóa tệp. Mỗi lần tải chỉ mở OCR một lần cho cả lượt đầu lẫn thử lại. PDF có số 11 trùng vẫn cho xác nhận bài làm câu 12.
- **Giả lập** lỗi 423 trên Chrome. Hai kích thước đều giữ đúng tệp và yêu cầu, không lộ mã lỗi, billing hoặc nguồn giả. **API thật** có 0 POST Vilao. Chưa thử với dịch vụ thật hoặc điện thoại vật lý. Không merge, push hoặc deploy.
- [Desktop](evaluation/worksheet-1440.png) · [Mobile](evaluation/worksheet-390.png) · [Lỗi giả lập trên desktop](evaluation/worksheet-error-1440.png) · [Lỗi giả lập trên mobile](evaluation/worksheet-error-390.png)

## AI giải đề từ tệp đính kèm · 17/12/2026

**Trạng thái** · Đã khắc phục các điểm chặn xử lý cục bộ trên `fix/v1-upload`. Chưa nghiệm thu lời giải AI thật vì tài khoản Vilao trả HTTP 423.

- **Tái hiện** với đề tốt nghiệp THPT tiếng Anh mã 1148 tìm thấy trong Downloads, khớp mô tả PDF scan 4 trang. Không có định danh tệp trong phiên cũ để chứng minh đó chính là bản đã tải. Tesseract đọc đủ 4 trang. Yêu cầu “Giải hết các câu trong đề” gắn với đúng tệp. Trước sửa, parser dừng toàn bộ khi vượt 30 câu, chưa đến bước gọi AI. Khi chỉ tăng trần để chẩn đoán, parser cũ tách sai số câu, nhầm các dòng sắp xếp a–e với lựa chọn A–D và nối lẫn đoạn đọc. Luồng cũ còn bắt buộc nguồn kể cả khi đề tự đủ thông tin.
- **Sửa** tách câu, nhóm hướng dẫn, điền khuyết, đoạn đọc nhiều trang và nhãn OCR lỗi. Đề có thể chứa tối đa 200 mục trong giới hạn tệp hiện có. Giải một câu, danh sách, khoảng số hoặc cả đề, giải thích lựa chọn, phân tích phương án sai, hỏi tiếp trong cùng hội thoại, dịch đoạn đọc và tổng hợp từ vựng. Chấm bằng Python và OCR Tesseract giữ nguyên.
- **Context và RAG** chia tối đa 3 câu cùng đoạn đọc mỗi nhóm, giới hạn JSON đầu vào 16.000 byte, đầu ra tối đa 900 token/câu. Tách đoạn đề theo trang khỏi tài liệu TF-IDF bổ trợ. Đề tự đủ dữ kiện có thể giải dù không có kết quả TF-IDF. Trích dẫn được đối chiếu số nguồn và câu trích với phần thực sự gửi. Không mặc định văn bản trùng khớp là bằng chứng đúng về nghĩa. Bản dịch và từ vựng chia theo trang, tối đa 2.300 ký tự mỗi phần.
- **Kiểm tra local** có 40 mục trên đề 1148, 39 số câu nhận diện được. Có 23 mục đủ cấu trúc A–D để đưa vào 9 nhóm, 17 mục cần kiểm tra gồm 15 mục thiếu đề hoặc lựa chọn rõ ràng, một số câu không đọc được và một chuỗi sắp xếp không toàn vẹn. Đây là độ đầy đủ cấu trúc, chưa đánh giá độ đúng của đáp án. Đề và OCR cá nhân không được đưa vào repo.
- **Giả lập** qua Streamlit AppTest với PDF thật. Mô phỏng nhóm 2 gặp 423 rồi thử lại, giữ 3 kết quả nhóm đầu, tiếp tục từ nhóm 2. Tổng cộng 10 lượt giả lập cho 9 nhóm, thêm 1 lượt hỏi tiếp câu 11. Câu 11 có đúng bốn lựa chọn ở trang 2, nhóm cuối có đoạn đọc trang 3–4. Tệp chỉ mở OCR một lần trong cả phiên thử. Không gửi đề cho Vilao.
- **Regression** đạt 80/80, gồm 67 test cũ giữ nguyên và 13 test mới trong [test_document_solver.py](tests/test_document_solver.py). Đề tự biên soạn 40 câu rõ trên 4 trang được xử lý đủ 40 câu theo thứ tự trong 14 nhóm. Đo lại 9 fixture OCR cũ vẫn đúng 20/20 số câu và 18/20 câu khớp đủ đề lẫn bốn lựa chọn.
- **Vilao thật** · Kiểm tra cấu hình provider vilao, endpoint POST `https://api.vilao.ai/v1/chat/completions`, model `gpt-4o-mini`, có khóa trong cấu hình local và dùng Bearer. Đúng 1 POST thăm dò ngắn, 0 retry. HTTP 423, phản hồi JSON có dấu hiệu `billing`. Dừng API ngay. Chưa xác minh được quyền sử dụng model, chất lượng đáp án, phân tích, dịch, từ vựng hoặc trích dẫn thực tế của model.
- **Tệp thay đổi** gồm `app.py`, `worksheet_ui.py`, `worksheets.py`, `solver.py`, `grading.py`, `llm.py`, `tests/test_document_solver.py` và `PROJECT_STATUS.md`. Không merge, push hoặc deploy.

## V1.2 · Độ chính xác nhận dạng đề · 17/12/2026

Trên `fix/v1-upload` đã thêm phân tích bố cục TSV Tesseract, đọc lại vùng nghi ngờ có giới hạn, cảnh báo gộp và ảnh đối chiếu. [Báo cáo và phân tích 17 mục](evaluation/document-accuracy-report.md).

- Đề 1148 thật giữ 39/40 số, 35/35 liên kết đoạn. Qua kiểm tra sơ bộ tăng 23 lên 30, mục cần xem giảm 17 xuống 10. So cùng chuẩn từ và lựa chọn tăng 10 lên 30/40. Chưa đạt 95%. Chạy lại trên repo sau sửa điều kiện hai số cạnh nhau cho đúng cùng 40 kết quả.
- Đề độc lập ETS ITP B raster lần đầu đúng 13/15 câu, còn lỗi trang chỉ một câu mỗi cột. Chưa đo lại đề B sau thay đổi cuối.
- Offline đạt 87/87 gồm 80 cũ và 7 mới. AppTest và giả lập tách khỏi kết quả OCR thật. Không đánh giá lại retrieval. 0 POST Vilao, chưa kiểm tra lại billing. Không merge, push hoặc deploy.

## AI Tutor V1.2 · 17/12/2026

Trên `fix/v1-upload` đã tách bài tự đủ dữ kiện khỏi yêu cầu nguồn, sửa fallback, lịch sử, gợi ý và hiển thị trích dẫn. [Báo cáo](evaluation/tutor-report.md) · [Kết quả](evaluation/tutor-v12-results.json).

- Vilao thật qua Streamlit AppTest đạt 60/60 POST HTTP 200, 0 retry, 56.968 token. Đã dùng hết ngân sách. Tổng hợp lần đo gần nhất theo ca cho 29/29 đáp án chính đúng, 25/29 đạt cả giải thích, 0/33 từ chối sai, 3/3 nguồn đã đối chiếu. Chưa đạt toàn diện về giảng dạy. Còn lỗi diễn đạt ở 1, 3, 12 và 13. Chưa đo lại mọi ca trên bản cuối.
- Offline đạt 95/95 unit test. Kho 15 tài liệu, 168 đoạn. Tra cứu hard / hardly trả 3 đoạn và 0 POST. Chrome phát lại phản hồi đã ghi, nguồn WHY mở trang 1 và fallback không có link. Chấm bài đính kèm kiểm tra giả lập. Tinh chỉnh chọn gợi ý và dọn câu dẫn kiểm tra offline.
- Không đổi OCR, provider, model. Không merge, push hoặc deploy.

## V1.2.1 · Phase A · 17/12/2026

Hoàn thành phân tích offline trên `fix/v1-upload`. [Bốn lỗi, phản hồi nguyên văn và giới hạn](evaluation/tutor-phase-a.md) · [Kết quả replay](evaluation/tutor-phase-a-replay.json) · [15 ca độc lập chưa chạy](evaluation/tutor-phase-b.json).

- Điều chỉnh hướng dẫn giải thích và chọn ngữ cảnh trong `rag.py`. Bốn ca 1, 3, 12 và 13 hiện có một mục phù hợp mỗi ca khi dựng lại nguồn. Không sửa tìm kiếm độc lập hay OCR.
- Offline đạt 106/106 unit test. Phát lại 65 lượt cũ, 59 lượt qua hàm giả lập, 6 lượt dừng cục bộ. Không có bằng chứng mới về chất lượng model.
- 0 POST Vilao. Điểm live gần nhất vẫn là 29/29 đáp án chính và 25/29 phần giải thích. Phase B chưa chạy. Dự kiến 17 POST gồm 4 ca cũ và 13 lượt cần model từ 15 ca mới, tối đa 19 khi tắt retry. Không merge, push hay deploy.

## V1.2.1 · Phase B · 17/12/2026

**FAIL** trên `fix/v1-upload`, HEAD `8246d906f59c0e9bc966312693a92ab7b617a6f2` kèm thay đổi cục bộ. [Báo cáo](evaluation/tutor-phase-b-report.md) · [Phản hồi, dấu vân tay mã nguồn và điểm từng lượt](evaluation/tutor-phase-b-results.json).

- Vilao thật qua Streamlit AppTest, 17 POST trên ngân sách 19, không retry, 17 HTTP 200, 13.899 token vào và 2.447 token ra. Thời gian trung bình của lượt có API 4,37 giây, P95 7,06 giây. Chưa có giá thực trả.
- Hồi quy đạt 4/4 đáp án chính và 1/4 lời giải đầy đủ. Độc lập đạt 10/12 đáp án và 7/12 lời giải. B07 bỏ sót một cách hiểu, B11 giải thích sai lời đáp, B14 diễn giải sai hạn chót. Giữ lịch sử 2/2, gợi ý không lộ đáp án 1/1, từ chối cục bộ đúng 2/2. Không có trích dẫn hiển thị để đo độ trung thực bằng model thật.
- Kiểm thử kỹ thuật 106/106 đạt. Tra cứu trả 3 đoạn, 0 POST. Ánh xạ nguồn đã thử bằng giả lập. Chưa sửa ứng dụng theo bộ độc lập. Không đổi đề, prompt, model, retrieval, OCR. Không merge, push hoặc deploy.

## V1.2.1 · Phase C · 17/12/2026

Hoàn tất chẩn đoán trên `fix/v1-upload`. [Báo cáo so sánh](evaluation/tutor-phase-c-report.md) · [Kết quả theo cấu hình](evaluation/tutor-phase-c-results.json). Không thay đổi hành vi ứng dụng.

- Offline khớp hash messages của 17/17 POST Phase B. Dùng lại 8 phản hồi C, phát lại D khớp 8/8. Không có nhãn trích dẫn trong 17 phản hồi thô Phase B. Không đo được độ chính xác trích dẫn thật.
- Vilao thật A và B dùng tổng cộng 16 POST mới, 0 retry, 16 HTTP 200, 7.338 token. Cả A, B, C đúng đáp án chính 6/8. B07 và B11 đều không đạt. B14 có cùng messages ở B và C, không có đoạn RAG trong prompt.
- Mỗi cấu hình chỉ có một mẫu mỗi ca. Chưa xác định nguyên nhân duy nhất hoặc nghiệm thu lại. Đề xuất đo lặp, kiểm tra riêng ngữ dụng và nhập nhằng, sau đó so sánh chính sách chọn nguồn và model khi được yêu cầu. Không merge, push hay deploy.

## V1.2.1 · Phase D · 17/12/2026

[Phân tích, kiểm kê và phép đo](evaluation/tutor-phase-d-report.md) · [Kết quả](evaluation/tutor-phase-d-after.json). Kho 15 tệp/168 đoạn → 20 tệp/192 đoạn. Giữ TF-IDF, cải thiện chia mục, xếp hạng, chọn ngữ cảnh, cache và trích dẫn.

- Offline trên 60 truy vấn, gia sư đạt Top 1 51/52, Hit@3 52/52. Tập độc lập đạt 11/12 và 12/12. Nguồn sai ngoài kho còn 3/8 ở gia sư và 6/8 ở tìm tài liệu.
- Unit test và Streamlit AppTest với mock đạt 112/112. Vilao thật 0 POST. Chưa xác minh chất lượng giảng dạy và trích dẫn thật. Còn nhiễu ở câu ngoài kho và câu hỏi hạn nộp. Dừng tại Phase D.

## V1.2.1 · Phase E · 17/12/2026

[Báo cáo](evaluation/tutor-phase-e-report.md) · [Đề và rubric](evaluation/tutor-phase-e-cases.json) · [40 lượt](evaluation/tutor-phase-e-results.json).

- Vilao thật 40/44 POST tính tại transport, 0 retry. Mini 6/20 HTTP 200, 13 lỗi 503, 1 lỗi kết nối. Sol 19/20 HTTP 200, 1 lỗi kết nối. N12 chưa xác minh. Chỉ 6 cặp đủ dữ liệu, đều hồi quy.
- Trên phản hồi chấm được, Mini đúng 5/6 và giải thích đạt 2/6. Sol đúng 18/18 và giải thích đạt 17/18. Đề xuất ưu tiên xác minh Sol, chưa đủ dữ liệu đối chứng độc lập để chốt mặc định.
- Offline 112/112 test đạt. Không đổi cấu hình, prompt hay retrieval. Dừng tại Phase E.

## V1.2.1 · Phase F · 17/12/2026

[Biên bản nghiệm thu](evaluation/tutor-phase-f-report.md). Local đã chuyển gpt-4o-mini sang gpt-6.1-sol, app.py chạy cổng 8517. Không đổi Render.

- Thật 10/15 POST gồm một lượt gián đoạn chưa rõ HTTP và một thử nghiệm stream. Đúng 7/7 đáp án nhận được (có F04b thay F04), gợi ý kín, N12 đúng, B14 thiếu đối chiếu Monday. Stream trả đúng model, TTFT 4,279 giây. Chưa bật hiển thị dần trong app.
- Offline 119/119 test đạt. Chrome 1440 và 390 px replay đạt cả hai chế độ, mở nguồn và thử lại lỗi giả lập. Chưa xác minh gián đoạn stream thật. Dừng tại Phase F.

## V1.2.2 · Document Solver & Grading · Phase A · 17/12/2026

**CONDITIONAL PASS.** [Báo cáo](evaluation/document-solver-report.md) · [Số liệu](evaluation/document-solver-results.json).

- Đề 1148, khóa Bộ. Baseline 15/17 đáp án và 14/17 giải thích. Đo lại 4 câu đạt 4/4. Độc lập 4/5 do câu 25 mất dấu chỉ từ đích, đã chặn khi mơ hồ. Tổng hợp gần nhất 21/22, chưa chạy lại toàn đề.
- Vilao thật 19 POST. Hội thoại 6/6 trên PDF mẫu, một lần đọc. Offline chấm 8/8 trạng thái, 125/125 test. Chrome 1440 và 390 px dùng replay và mock. Cần thêm bộ độc lập và xác minh scan. Dừng sau Phase A.

## V1.2.3 · Vision OCR Feasibility & Hybrid OCR · Phase A · 17/12/2026

**CONDITIONAL PASS.** [Báo cáo chi tiết](evaluation/vision-ocr-report.md) · [Số liệu từng request](evaluation/vision-ocr-results.json).

- **API thật (Vilao `gpt-6.1-sol`).** Tổng **15/15 POST** đếm tại HTTP transport, 0 retry: **9/15 HTTP 200** (`12.205` input + `4.216` output = `16.421` token, độ trễ TB `20,02` giây, ước tính `86,892` VND, chưa có hóa đơn thực tế) và **6/15 `ConnectionError`**. Phát hiện ngưỡng payload trên Vilao quanh **~212 KB**: 9/9 request `<= 211,7 KB` đều HTTP 200, 6/6 request PNG `>= 213,3 KB` gặp lỗi kết nối.
- **Xác minh Vision (1 POST).** Ảnh tổng hợp (`KQX-7942-VNP`) đạt 100%: đọc nguyên văn, đúng thứ tự A–D, nhận đúng từ gạch chân `report` ở lần xuất hiện thứ 2 và mã ngẫu nhiên không có trong prompt.
- **Đề 1148 (11 POST cho 10 mục OCR lỗi + Q25 mất dấu gạch chân).** 5/11 HTTP 200, 6/11 lỗi kết nối (PNG > 212 KB). Hybrid nâng khớp nguyên văn từ **30/40 → 33/40** (+Q21, +Q24, +Q34), giữ **39/40** số câu, giảm xác nhận thủ công từ **11 → 7**, **0/30** suy giảm câu đúng và **0 bịa chữ** (Q8 đánh dấu `[illegible]` chữ mờ thật). Q10 sửa đúng `December 31st` nhưng rơi 1 chữ số `8` trong số điện thoại.
- **Bộ độc lập ETS TOEFL ITP B (3 POST dùng JPEG < 100 KB).** 3/3 HTTP 200: Q11 đạt 100%, Q14–Q15 tách chính xác bố cục hai cột nâng raster từ **13/15 → 15/15**, và Written Expression Q16 (chưa dùng tinh chỉnh, bị cắt cạnh phải) nhận đúng 2 vùng gạch chân A/C với **0 bịa chữ**.
- **Offline & Unit test.** **132/132** test PASS (125 cũ giữ nguyên + 7 test mới trong [test_vision_ocr.py](tests/test_vision_ocr.py)). Cắt 15 vùng ảnh mất `0,896` giây, đỉnh RAM tiến trình cha `114,67` MiB. Không sửa luồng ứng dụng, không bật Vision tự động, không đổi RAG/Grading/model/provider, không merge/push/deploy. Còn vướng: cần Phase B nén JPEG/WebP `< 150 KB` để kiểm tra lại 6 mục lỗi mạng trên đề 1148 và chặn lệch chuỗi số dài. Dừng sau Phase A.

## V1.2.3 · Vision OCR Optimization & Reliability · Phase B · 17/12/2026

**CONDITIONAL PASS.** [Báo cáo chi tiết](evaluation/vision-ocr-phase-b-report.md) · [Số liệu 40 câu & từng request](evaluation/vision-ocr-phase-b-results.json).

- **API thật (Vilao `gpt-6.1-sol`).** Tổng **10/12 POST** tại HTTP transport, 0 retry: **9/10 HTTP 200** (`11.168` input + `4.331` output = `15.499` token, độ trễ TB `12,86` giây, ước tính `83,594` VND, chưa có `actual_cost`) và **1/10 `ConnectionError`** (`Q10` ở `120,6 KB`, chứng minh chưa thể kết luận giới hạn cứng 212 KB). Toàn bộ 10 request đều có ảnh JPEG `< 93 KB` và full HTTP body `< 126 KB`.
- **Đề 1148 (7 POST cho 6 mục lỗi mạng Phase A + Q10).** **6/6** mục lỗi mạng Phase A (`Q7, Q11, Q25, Q26, Q33, Q37`) đều HTTP 200. `Q11` và `Q33` khôi phục nguyên văn 100%, nâng Hybrid lên **34/40** khớp nguyên văn chặt (`35/40` đủ giải), **39/40** số câu (`Q7` và `Q8` mất mực vật lý, đã xác minh `Q8` ở 300 DPI offline), **0/30** suy giảm câu đúng, **6/40** cần xác nhận và **0 False READY** sau khi thêm guard số học (`Q10`) và guard độ dài câu gạch chân (`Q37`).
- **Bộ độc lập (3 POST tự động gắn cờ, 3/3 HTTP 200).** ETS ITP B `Q14–Q15` tách chính xác 2 cột (guard số học chặn mất năm `1892/1943` của Q15); Written Expression `Q16` toàn chiều rộng (mới) khớp 100% câu + 4 vùng gạch chân A–D; ETS TOEIC `Q131` khớp 100% A–D (`READY`).
- **Offline & Unit test.** **135/135** test PASS (132 cũ + 3 nhóm test Phase B trong [test_vision_ocr.py](tests/test_vision_ocr.py)). Không sửa ứng dụng chính, không bật Vision tự động, không đổi RAG/Grading/model/provider, không merge/push/deploy. Còn vướng: tách đoạn `paragraph N` trên scan nhiễu còn lệch (`Q25, Q26, Q37`) và lỗi kết nối thoáng qua. Dừng sau Phase B.

## V1.2.3 · Hybrid OCR Integration & UX · Phase C · 17/12/2026

**CONDITIONAL PASS.** [Báo cáo chi tiết](evaluation/vision-ocr-phase-c-report.md) · [Số liệu JSON](evaluation/vision-ocr-phase-c-results.json).

- **Tích hợp ứng dụng (opt-in).** Tách [vision_ocr.py](vision_ocr.py) và [hybrid_ocr.py](hybrid_ocr.py) vào production; tích hợp panel `"Cải thiện nhận dạng bằng AI"` (chỉ chạy khi người dùng bấm) và `SessionVisionCache` theo phiên vào [worksheet_ui.py](worksheet_ui.py); cập nhật nguyên tắc lâu dài vào [AGENTS.md](AGENTS.md). Không tự động gửi ảnh khi upload/rerun.
- **API thật (Vilao `gpt-6.1-sol`).** **6/12 POST** tại HTTP transport, 0 retry, **6/6 HTTP 200** (`7.136` input + `2.866` output = `10.002` token, độ trễ TB `13,30`s, payload `14,0–128,3 KB`, ước tính `57,726` VND).
- **Đề 1148 & Đối chiếu Phase B.** Đã giải thích phép cộng Phase B (`29` sạch + `3` Phase A + `2` Phase B = `34/40` chuẩn chặt vì Q25 bị tách khỏi mốc `30` văn bản thuần). Phase C khôi phục **Q10** (`December 31st.` + `0123888888`) → **35/40** chuẩn chặt (`36/40` văn bản thuần), `39/40` số câu, `4/40` cần xác nhận (`Q7, Q8, Q26, Q37`). Còn **1 False READY ở Q25** do crop đoạn 2 cắt nửa dưới.
- **Bộ độc lập (2 POST mới, 2/2 HTTP 200).** Written Expression `Q17` khớp 100% câu + 4/4 vùng gạch chân A–D; ETS TOEIC `Q132` khớp 100% A–D (`READY`).
- **Offline & Unit test.** **137/137** test PASS. Chưa chạy Chrome trực quan 1440/390 px cho panel opt-in mới. Không đổi model/provider/RAG/Grading; không merge, push hoặc deploy. Dừng sau Phase C.

## V1.2.3 · Document Reliability & Full Exam Acceptance · Phase D · 17/12/2026

**CONDITIONAL PASS.** [Báo cáo nghiệm thu](evaluation/full-exam-report.md) · [Số liệu JSON](evaluation/full-exam-results.json).

- **Sửa P0 False READY & Progressive Context Expansion.** Cải thiện `find_passage_regions` (Level 1–3) trong [vision_ocr.py](vision_ocr.py) và thêm guard từ lặp gạch chân trong [hybrid_ocr.py](hybrid_ocr.py). Khôi phục **3/3 HTTP 200** (`Q25` đúng lần 2 `their → Seeding machines`, `Q26` & `Q37` nguyên văn câu gạch chân), nâng đề 1148 lên **38/40 (95,0%) exact match**, **0 False READY**, **2/40** cần xác nhận (`Q7, Q8` mất mực vật lý), **0/29** suy giảm câu sạch.
- **API thật (Vilao `gpt-6.1-sol`).** Tổng **22/25 POST**, 0 retry, **22/22 HTTP 200** (`77.486` token, ước tính `317,024` VND): 3 Vision (`Q25, Q26, Q37`), 14 nhóm Full Exam Solver (38 câu READY, bỏ qua `Q7, Q8`; chưa ghi được bảng đáp án mới do lỗi `sol.items` trong script evaluator, không chạy lại để giữ ngân sách), 3 coaching hỏi tiếp, 2 câu độc lập Written Expression mới (`Q18, Q24` đạt 4/4 lựa chọn & 4/4 gạch chân).
- **Offline, Grading & Unit test.** Chấm 40 câu bằng Python đạt 100% logic (`12/20` → `13/20` sau sửa Q15, loại câu chưa xác nhận/sai định dạng/thiếu khóa, không dùng đáp án AI làm khóa chuẩn). **138/138** unit test PASS. Chưa chạy Chrome trực quan 1440/390 px. Không đổi model/provider/RAG/Grading; không merge, push hoặc deploy. Dừng sau Phase D.

## V1.2 · Nghiệm thu cuối (Final Acceptance) · 17/12/2026

**CONDITIONAL PASS.** [Báo cáo nghiệm thu cuối](evaluation/v1.2-final-report.md) · [Số liệu JSON](evaluation/v1.2-final-results.json).

- **Khôi phục & Evaluator mới.** Không khôi phục được 14 phản hồi Solver Phase D do lỗi `sol.items` trước khi lưu. Đã xây [evaluation/solver_acceptance.py](evaluation/solver_acceptance.py) hỗ trợ checkpoint từng nhóm 3 câu, resume và chấm offline; đã kiểm thử mock ngắt/resume trước khi gọi API thật.
- **Full Exam Solver (Vilao `gpt-6.1-sol`).** **17/18 POST**, 0 retry, **17/17 HTTP 200** (`44.735` input + `10.465` output = `55.200` token, `647,85`s, ước tính `219,386` VND). Xử lý đủ **38/38 câu READY** (`Q7, Q8` bị loại đúng thiết kế). Đối chiếu 22 khóa Bộ: **15/15 (100%)** chính xác trên câu được `checked_grade` chấp nhận (0 câu chọn sai A–D), **15/22 (68,2%)** recall do 7 câu bị từ chối bởi `checked_grade`/`ambiguous_reference` (`Q1, 5, 6, 9, 18, 23, 25`).
- **Grading, Độc lập & Unit test.** Grading Tests A–F (40 câu, offline Python, 0 POST) đạt **6/6 (100%)**. Độc lập offline trên ETS ITP B Written Expression nhận diện **22 câu (`16–37`)**. **139/139** unit test PASS.
- **Chrome QA & Git/Render Audit.** Chrome 1440px/390px **NOT VERIFIED** (timeout chờ quyền duyệt `localhost:8517`). Git sạch secret, `.env`/`.venv` được ignore; Render cần cài gói hệ thống `tesseract-ocr`. Không commit, merge, push hoặc deploy. Dừng sau V1.2 Final Acceptance.

## V1.2 · Release Blocker Resolution · 17/12/2026

**CONDITIONAL PASS (0 POST Vilao).** [Báo cáo xử lý blocker](evaluation/v1.2-blocker-report.md) · [Số liệu JSON](evaluation/v1.2-blocker-results.json).

- **Audit Ground Truth & Replay.** Xác nhận repo chỉ có 22 khóa Bộ từ V1.2.2 (18 câu còn lại chưa có khóa chính thức, tách biệt với khóa giả lập Grading). Đã sửa `normalize_for_match` + `quote_matches_source` trong [grading.py](grading.py) (chặn 7/7 ca đối chứng thay đổi nghĩa) và truyền `Question.underlined_spans` qua [worksheets.py](worksheets.py)/[hybrid_ocr.py](hybrid_ocr.py) sang `ambiguous_reference` cho Q25. Replay offline khôi phục Q1; `raw_ok = 20/22`.
- **Hiệu năng & Độc lập.** 17 POST Solver có độ trễ TB `38,10`s, P50 `32,49`s, P95 `89,31`s (do 4 batch cắt ranh giới đoạn đọc bị tách sub-group). Đã tách rõ 4 câu từng dùng (`Q16, 17, 18, 24`) khỏi 11+ câu chưa từng dùng trên ETS ITP B Written Expression.
- **Chrome Headless & Unit test.** Chạy Google Chrome headless trên `localhost:8517` chụp [1440×900](evaluation/chrome-v12-1440.png) và [390×844](evaluation/chrome-v12-390.png) (0 POST). **140/140** unit test PASS. Không commit, merge, push hoặc deploy. Dừng sau Blocker Resolution.

## V1.2 · Final Evidence Completion · 17/12/2026

- **Khóa chính thức 40/40 câu đề 1148.** Đã tải `11.TiengAnh_2018.pdf` (trang 2, cột 1148), xác minh trực quan từng hàng và lưu tại [official-key-1148.json](evaluation/official-key-1148.json) (khớp 22/22 khóa cũ, 0 khác biệt).
- **Đối chiếu 40 câu & giải thích `20/22` vs `21/22`.** `Q30` bị ghi đè `raw_content` trong `CP #10` do tách 2 POST (dù `before_val = C` vẫn đúng). Trên toàn bộ 40 khóa chính thức: `raw_correct = 30/32 (93,8%)`, `before_fix = 25/38` READY (`25/40` E2E).
- **API thật (1/1 POST Vilao `gpt-6.1-sol` cho riêng Q25).** HTTP 200 (`6,85`s, `2.123` token, ước tính `9,0` VND): `Q25` trả **`D == D`**, giải thích đúng `Seeding machines` kèm trích dẫn nguyên văn, vượt `checked_grade` → tổng **`26/38` READY (`26/40` E2E)**.
- **Độc lập thực sự (12 câu `Q19–23, Q25–31` ETS ITP B Written Expression, offline).** `12/12` số câu, `11/12` thân câu, `0/12` A–D/gạch chân (do bố cục nhãn dưới dòng không có Vision).
- **Unit test & Kết luận.** **140/140 PASS**. Local: **PASS** · Git commit: **READY** · Production Render: **CONDITIONAL** (cần `tesseract-ocr` Linux & Playwright tương tác nếu yêu cầu). Không commit, push, merge hay deploy. Dừng tại đây.
