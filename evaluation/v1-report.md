# Chốt bản demo V1 của TOEIC Tutor AI

**Mốc bàn giao trước Bước 2.** Bản sao phát hành cục bộ nạp đủ nguồn và đạt toàn bộ kiểm thử. Cả hai ca Vilao thật đạt theo tiêu chí đã ghi trước. Xem [trạng thái hiện tại](../PROJECT_STATUS.md) và [lần xác minh Vilao trên giao diện V1](v1-live-check.md).

Thư mục dự án tại thời điểm kiểm tra chưa có metadata Git. Danh sách tệp được kiểm tra trong repo tạm.

## Dữ liệu đi cùng mã nguồn

Trước khi sửa, `git check-ignore -v` trong repo tạm trả quy tắc `/data/*` ở cả năm đường dẫn mới. Sau khi thêm ngoại lệ cho từng tên, lệnh verbose trả đúng các dòng `!/data/...`. Cả năm đường dẫn xuất hiện trong kết quả `git ls-files --others --exclude-standard` của repo tạm có các tệp dự kiến phát hành.

Một bản sao thứ hai được tạo chỉ từ danh sách tệp Git nhìn thấy. AppTest chạy từ bản sao này với môi trường đã loại các biến cấu hình và khóa LLM. Luồng nạp mặc định của Streamlit báo **9 tài liệu · 98 đoạn văn bản**.

| Tệp mặc định | Đoạn |
|---|---:|
| 01-tu-loai.md | 6 |
| 02-ngu-phap.md | 7 |
| 03-tu-vung.txt | 3 |
| 04-toeic-parts.pdf | 9 |
| 05-ngu-phap-toeic.md | 17 |
| 06-tu-vung-toeic.md | 13 |
| 07-listening-toeic.md | 13 |
| 08-reading-toeic.md | 12 |
| 09-cac-tu-de-nham.txt | 18 |

Danh sách bản sao chỉ có chín tệp mẫu trong `data/` và có `.env.example` với giá trị khóa trống. `.env`, Streamlit secrets, `.venv` và tệp PDF, TXT hoặc Markdown ngoài danh sách mẫu đều được thử quy tắc bỏ qua. Quét giá trị khóa đang cấu hình cùng các mẫu token thông dụng trên nội dung bản sao cho kết quả 0 khớp.

## Kết quả kiểm thử

| Phạm vi | Kết quả |
|---|---|
| Retrieval offline trên 12 câu | Hạng 1 đủ bằng chứng ở 6/8 câu có đáp án. Top 3 đủ ở 8/8. Cả bốn câu thiếu dữ kiện có đoạn trùng từ khóa. |
| Unit test tại workspace | **38/38 đạt**. |
| Unit test và AppTest tại bản sao phát hành | **38/38 đạt**, có kiểm tra timeout, retry và lỗi API bằng phản hồi giả lập. Phiên thử bản sao chỉ chạy cục bộ. |
| Vilao AI thật | **2/2 đạt**, 2 POST HTTP 200, một POST mỗi ca và 0 retry. |

Hai ca được chọn và ghi kỳ vọng trước khi gọi. [Bộ 12 câu](demo-questions.json) · [Kết quả retrieval](demo-final.json) · [Kế hoạch live](v1-live-plan.json) · [Phản hồi và kết quả chấm live](v1-live.json)

| Ca | Bằng chứng retrieval | Kết quả thực tế | Kết luận |
|---|---|---|---|
| D03 · Viết email thay mặt giám đốc | `06-tu-vung-toeic.md` §9 đủ bằng chứng ở hạng 2. Đoạn hạng 1 thiếu cụm cần trả lời. | AI trả lời `on behalf of`, giải thích cách dùng và dẫn đúng `[S2]`. Thời gian 2,99 giây. | **PASS** |
| D11 · Người phụ trách đào tạo và số phòng tại Hillview Library | `08-reading-toeic.md` §7 trùng tên thư viện và nội dung đào tạo ở hạng 1, thiếu cả hai chi tiết được hỏi. | Kết quả RAG là “Chưa tìm thấy thông tin trong tài liệu.” với danh sách nguồn trống. Model thô thêm `[S1]` vào lời từ chối và RAG bỏ nhãn này. Thời gian 1,15 giây. | **PASS** |

Thay đổi V1 nằm ở `.gitignore`, `README.md`, kế hoạch và kết quả live cùng báo cáo này. Phạm vi bàn giao kết thúc ở bản kiểm thử cục bộ. Việc đối chiếu index và nội dung staged của checkout Git thật còn chờ xác minh.

~~~powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -X utf8 -m streamlit run app.py
~~~
