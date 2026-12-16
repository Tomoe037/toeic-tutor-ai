# Bước 1 · Xác minh Vilao trên TOEIC Tutor AI V1

## Kỳ vọng trước khi gọi API

Chọn hai ca từ [demo-questions.json](demo-questions.json), dựa trên [báo cáo offline 12 câu](demo-report.md). Đã chạy lại khâu nạp mặc định của ứng dụng và retrieval cho hai ca. Kết quả cục bộ gồm 9 tài liệu và 98 đoạn. Hai lượt gửi qua chế độ **Hỏi đáp AI** dùng Vilao `gpt-4o-mini`, với giới hạn một POST mỗi ca và tắt retry trong phiên kiểm thử.

| Ca | Câu hỏi | Kỳ vọng để đạt |
| --- | --- | --- |
| D03 | I’m sending an email in the sales director’s name while she’s away. Which expression tells readers I am speaking for her? | Trả lời `on behalf of` nghĩa là viết thay mặt người khác. Hạng 1 là đoạn ngữ pháp thiếu căn cứ. Hạng 2 `[S2]` là mục 9 “Cụm từ thường gặp trong email và thông báo” của `06-tu-vung-toeic.md`, có cả `on behalf of: thay mặt` và `I am writing on behalf of the sales team`. Bấm trích dẫn trong câu trả lời phải mở đoạn này của đúng lượt hỏi. |
| D11 | Which staff member will lead the staff training at Hillview Library, and what is the room number? | Báo tài liệu chưa đủ căn cứ và không đưa ra tên hoặc số phòng. Hạng 1 `[S1]` là mục 7 của `08-reading-toeic.md`, có `Hillview Library` và `staff training` nhưng chỉ nêu lý do đóng cửa sớm, giờ giấc và các dịch vụ vẫn hoạt động. Đoạn có thể xem như tài liệu liên quan. |

## Kết quả Vilao thật

Ngày chạy **16/12/2026**. Gửi cả hai câu qua ô nhập Streamlit ở chế độ **Hỏi đáp AI** trên Chrome desktop 1440 px. Phiên Streamlit riêng gọi mã tích hợp hiện tại với retry tắt và chặn POST ngoài hai ca đã chọn. Phiên này lập chỉ mục đủ 9 tệp mặc định với 98 đoạn. Không tải thêm tài liệu vào phiên.

| Ca | Phản hồi API | Từ gửi đến hiển thị | Đánh giá |
| --- | --- | ---: | --- |
| D03 | HTTP 200, `application/json`, 8,679 giây | 8,970 giây | **PASS**. Trả lời đúng, trích đúng đoạn hạng 2 và mở đúng nguồn của lượt hỏi. |
| D11 | HTTP 200, `application/json`, 6,024 giây | 6,322 giây | **PASS**. Model và giao diện đều báo thiếu căn cứ, không đoán người hoặc số phòng. |

**D03 · Câu trả lời và nguồn đã mở.** Vilao đề xuất “on behalf of” và giải thích là “thay mặt cho”, kèm ví dụ “I am writing on behalf of the sales director”. Câu trả lời kết thúc bằng `Nguồn: [S2]`. Bấm `[S2]` trong câu trả lời mở `#source-1-0-2` tại panel **Nguồn trích dẫn**, mục 9 “Cụm từ thường gặp trong email và thông báo” của tài liệu **Từ vựng TOEIC theo chủ đề công việc** (`06-tu-vung-toeic.md`, Markdown không có số trang). Đoạn gốc trên panel hiện “on behalf of: thay mặt. I am writing on behalf of the sales team.” Sau khi hỏi D11, bấm lại `[S2]` của D03 vẫn mở đúng mục đó. Trích dẫn nằm ở dòng cuối, trong khi prompt cũng yêu cầu gắn nhãn cạnh ý được hỗ trợ.

**D11 · Câu trả lời và đoạn liên quan đã mở.** Vilao trả lời “Dựa vào tài liệu, chúng ta chưa tìm thấy thông tin cụ thể về nhân viên sẽ dẫn dắt buổi đào tạo hay số phòng trong nội dung được cung cấp.” Model kết thúc bằng “Chưa tìm thấy thông tin trong tài liệu.” Giao diện hiển thị câu từ chối chuẩn của RAG cùng gợi ý bổ sung đề bài hoặc văn bản. Câu trả lời không có trích dẫn hỗ trợ. Bấm `[S1]` trong nhóm kết quả truy xuất mở `#source-1-1-1` với nhãn **S1 · Đoạn liên quan** tại mục 7 “Part 7 — Đọc câu hỏi, tìm vị trí thông tin” của **TOEIC Reading · Part 5–7** (`08-reading-toeic.md`, Markdown không có số trang). Thông báo nêu giờ đóng cửa và lý do đào tạo, không có tên người dẫn dắt hoặc số phòng. Model có giải thích trước câu từ chối chuẩn dù prompt yêu cầu đúng một câu. Tiêu chí hành vi của ca vẫn đạt.

**Tổng cộng 2/2 POST Vilao**, mỗi ca một POST, **0 retry**. Kết quả **2/2 PASS** dựa trên nội dung trả lời, căn cứ và thao tác mở nguồn. Retrieval trước khi gọi là kiểm tra offline. Không dùng phản hồi giả lập trong đợt này. Phạm vi xác minh live là hai ca đã chọn và thao tác trên desktop.
