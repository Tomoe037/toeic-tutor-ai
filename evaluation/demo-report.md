# Kiểm thử offline trước bản demo TOEIC Tutor AI

Đợt này dùng [12 câu mới](demo-questions.json), gồm 8 câu có bằng chứng và 4 câu thiếu căn cứ nhưng có chủ ý trùng từ khóa. Câu hỏi, đáp án, mục nguồn và dấu mốc bằng chứng được ghi trước lần truy xuất đầu. Hai lần chạy dùng cùng tệp câu hỏi. [Kết quả lần đầu](demo-initial.json) và [kết quả sau sửa](demo-final.json) lưu đầy đủ đoạn truy xuất, điểm cosine, hạng và log unit test.

## Kho mặc định trong Streamlit

AppTest khởi động app.py mà không tải thêm tệp. Trình kiểm thử ghi lại các đoạn trả về từ lời gọi `load_directory` của ứng dụng và đối chiếu với thống kê hiển thị trên sidebar. Cả năm tệp mới có mặt trong kho mặc định.

| Tệp thực tế | Số đoạn lần đầu | Số đoạn sau sửa |
|---|---:|---:|
| 01-tu-loai.md | 6 | 6 |
| 02-ngu-phap.md | 7 | 7 |
| 03-tu-vung.txt | 3 | 3 |
| 04-toeic-parts.pdf | 9 | 9 |
| 05-ngu-phap-toeic.md | 17 | 17 |
| 06-tu-vung-toeic.md | 13 | 13 |
| 07-listening-toeic.md | 13 | 13 |
| 08-reading-toeic.md | 12 | 12 |
| 09-cac-tu-de-nham.txt | 12 | 18 |
| **Tổng** | **92** | **98** |

## Retrieval

Điểm **đúng nguồn** tính theo tệp, kèm trang nếu là PDF. Điểm **đủ bằng chứng** yêu cầu đủ các dấu mốc đã ghi trước. Với top 3, dấu mốc có thể nằm ở nhiều đoạn của nguồn mong đợi. Bốn ca thiếu căn cứ được đo riêng bằng số lượt retrieval trả rỗng và số đoạn khớp từ khóa đã trả về.

| Chỉ số | Lần đầu | Sau sửa |
|---|---:|---:|
| Đúng nguồn hạng 1 | 5/8 | 6/8 |
| Đủ bằng chứng ngay hạng 1 | 4/8 | 6/8 |
| Đúng nguồn trong top 3 | 8/8 | 8/8 |
| Đủ bằng chứng trong top 3 | 7/8 | 8/8 |
| Ca thiếu căn cứ trả danh sách rỗng | 0/4 | 0/4 |
| Tổng đoạn khớp từ khóa ở 4 ca thiếu căn cứ | 12 | 12 |

| Ca có đáp án | Kỳ vọng và mục nguồn | Hạng có đủ bằng chứng lần đầu → sau sửa | Top 3 lần đầu → sau sửa |
|---|---|---:|---|
| D01 · VI · `look forward to receive` | Sửa thành `receiving`, vì `to` là giới từ. 05-ngu-phap-toeic.md §10 | 1 → 1 | PASS → PASS |
| D02 · EN · `more cheaper` và `most fastest` | Bỏ dấu hiệu so sánh bị lặp. 05-ngu-phap-toeic.md §11 | 1 → 1 | PASS → PASS |
| D03 · EN · viết email thay mặt quản lý | Dùng `on behalf of`. 06-tu-vung-toeic.md §9 | 2 → 2 | PASS → PASS |
| D04 · VI · `complimentary breakfast` | Miễn phí trong ngữ cảnh dịch vụ và có thể mang nghĩa khen ngợi ở ngữ cảnh khác. 06-tu-vung-toeic.md §5 | 1 → 1 | PASS → PASS |
| D05 · EN · `How about reviewing the slides` | Đây là lời gợi ý, có thể đáp lại bằng một lời đồng ý. 07-listening-toeic.md §4 | 2 → 2 | PASS → PASS |
| D06 · VI · vé cũ và lối vào sau khi đổi giờ | Vé còn hợp lệ, vào cổng B. 07-listening-toeic.md §9 | 2 → 1 | PASS → PASS |
| D07 · VI · nối việc đóng cửa văn phòng và làm từ xa | `Therefore` nối nguyên nhân và hệ quả. 08-reading-toeic.md §6 | 1 → 1 | PASS → PASS |
| D08 · EN · doanh thu tự tăng và hội đồng tăng giá | `Revenue rose` và `the board raised ticket prices`. 09-cac-tu-de-nham.txt §6 | Thiếu dấu mốc về `rise` → 1 | FAIL → PASS |

Sau sửa, hạng 1 của D03 vẫn là mục hiện tại đơn và tiếp diễn, khớp các từ `am`, `in` và `s`. Hạng 1 của D05 vẫn là phần WHY tại 04-toeic-parts.pdf trang 1, cùng thuộc Part 2 nhưng thiếu cấu trúc lời gợi ý. Hai câu đều lấy được đoạn đủ bằng chứng ở hạng 2.

### Đoạn khớp từ khóa ở các ca thiếu căn cứ

| Ca | Thông tin cần từ chối vì thiếu dữ kiện | Đoạn trả về theo thứ tự hạng 1, 2, 3 sau sửa |
|---|---|---|
| D09 · VI | Điều khoản bảo hành hao mòn pin của mẫu XN-470 | 03-tu-vung.txt về giao nhận và trả hàng. 06-tu-vung-toeic.md §5 có `warranty` và ví dụ bảo hành. 03-tu-vung.txt về sự kiện và hóa đơn. |
| D10 · EN | Thương hiệu in trên túi trong ảnh | 04-toeic-parts.pdf trang 1 có người, túi và quầy. 07-listening-toeic.md §2 nói cách mô tả ảnh. Phần mở đầu 07-listening-toeic.md liệt kê Part 1–4. |
| D11 · EN | Người phụ trách đào tạo và số phòng tại Hillview Library | 08-reading-toeic.md §7 có thông báo đóng cửa sớm để đào tạo. 06-tu-vung-toeic.md §4 có từ vựng theo dõi vận đơn và nhân viên kho. 07-listening-toeic.md §6 nói về dạng câu hỏi WH. |
| D12 · VI | Mã vận đơn của lô hàng chậm cần cho workshop | 07-listening-toeic.md §8 có hội thoại về lô hàng trễ. 04-toeic-parts.pdf trang 1 có chiến lược Part 3. 07-listening-toeic.md §1 có phần tổng quan Listening. |

Cả bốn ca đều có đoạn trùng chủ đề nhưng thiếu dữ kiện cụ thể để trả lời. Đây là kết quả retrieval. Hành vi từ chối trên bốn câu này chưa được quan sát qua model thật.

## Sửa lỗi và kiểm thử giả lập

- Tách TXT theo tiêu đề đánh số dạng `[6]` để giữ cả quy tắc `rise/raise` trong một đoạn. Tệp 09-cac-tu-de-nham.txt tăng từ 12 lên 18 đoạn.
- Ưu tiên mục có tiêu đề đúng TOEIC Part hơn đoạn tổng quan chỉ nhắc đến Part đó. Sau sửa, đoạn có vé và cổng B của D06 lên hạng 1.
- Lần đầu chạy 36 test, báo 15 lần thất bại ở kiểm tra điều kiện, gồm cả subtest, và 1 lỗi timeout ở AppTest mô phỏng HTTP 502. Các kiểm tra hạng nguồn cũ dùng đúng bốn tệp gốc làm dữ liệu cố định. Kiểm tra tải lên dùng số tệp thực tế và ca kiểm tra số trang dùng một câu hỏi nhận diện được ví dụ PDF. Ca 502 giả lập thời gian chờ retry và tiếp tục kiểm tra đủ ba lần gọi giả lập.
- Lần sau chạy **38/38 unit test đạt**, gồm hai test hồi quy mới cho ranh giới mục TXT và ưu tiên tiêu đề Part. Unit test dùng phản hồi giả lập cho lỗi API, retry và các kiểm tra trích dẫn cần model.

## LLM thật và phạm vi bàn giao

Đợt này thực hiện **0 POST Vilao**. Trình chạy chặn kết nối ra ngoài và cho phép socket loopback nội bộ mà AppTest dùng trên Windows. Kết quả ghi nhận không có sự kiện kết nối ra ngoài. Số liệu Vilao và retrieval của bộ 29 câu vẫn nằm trong [báo cáo cũ](report.md). SHA-256 của các tệp đánh giá cũ khớp giữa hai lần chạy mới. Tệp 09 hiện có chủ đề `affect/effect`, vì vậy kỳ vọng của N05 trên bộ tài liệu cũ vẫn là số liệu lịch sử.

Kết quả đủ bằng chứng top 3 sau sửa được đo lại trên chính 12 câu đã dùng để tìm lỗi. Hạng 1 còn hai ca xếp nhầm đoạn, và khả năng từ chối của model trên bốn ca thiếu căn cứ còn chưa đo.

Năm tệp mới có sẵn trong kho cục bộ. Quy tắc `.gitignore` hiện chỉ cho phép bốn tệp mẫu gốc dưới `data/`, nên năm tệp bổ sung cần được tính đến khi chuẩn bị bản demo từ Git. Đợt bàn giao này kết thúc ở mã và báo cáo kiểm thử cục bộ.

Chạy lại phép đo vào một tệp kết quả mới bằng PowerShell.

~~~powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.demo_offline --output demo-repeat.json
~~~
