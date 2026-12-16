# Kiểm thử giao diện TOEIC Tutor AI trước V1

Lượt yêu cầu không có ảnh đính kèm mới. Ảnh giao diện hiện có trong repo và bản chụp app trước khi sửa được dùng làm mốc bố cục. Bản sau dùng nhận diện và thành phần Streamlit của TOEIC Tutor AI.

## Ảnh trước và sau

| Kích thước và chế độ | Trước | Sau |
|---|---|---|
| Desktop 1440 × 960, Hỏi đáp AI với phản hồi giả lập | [Ảnh trước](../docs/ux-before-desktop.png) | [Ảnh sau](../docs/ux-after-desktop.png) |
| Mobile 390 × 844, Tra cứu tài liệu cục bộ | [Ảnh trước](../docs/ux-before-mobile.png) | [Ảnh sau](../docs/ux-after-mobile.png) |

## Thao tác đã kiểm tra

| Chế độ | Desktop | Mobile |
|---|---|---|
| Hỏi đáp AI | Chọn câu gợi ý WHY, xác nhận câu chỉ điền vào ô nhập, rồi gửi. Bấm citation để mở đoạn gốc ở vùng bên phải. Chọn câu hỏi tiếp và kiểm tra lịch sử vẫn chỉ có câu đã gửi. Gửi câu hỏi thiếu dữ kiện về số phòng tại Hillview Library, rồi bấm lại nguồn ở lượt trước. | Gửi câu WHY, bấm citation và mở đúng đoạn bên dưới. Gửi câu thiếu số phòng tại Hillview Library và thấy hướng dẫn bổ sung tài liệu. |
| Tra cứu tài liệu | Đổi chế độ và kiểm tra placeholder. Gửi câu WHY, đọc phần xem trước và mở đoạn gốc. Gửi câu ngoài kho để kiểm tra thông báo khi không có kết quả. | Mở nguồn bên dưới câu WHY. Hai đoạn trong cùng `07-listening-toeic.md` có tên mục riêng. Đoạn PDF hiển thị trang 1. Câu ngoài kho trả thông báo thiếu thông tin. |

Chrome xác nhận các cột xếp dọc ở 390 px, không phát sinh cuộn ngang. Ô nhập gốc của Streamlit vẫn ở đáy viewport khi cuộn đến nguồn. Citation dùng định danh hội thoại, lượt hỏi và hạng nguồn để mở đoạn tương ứng. Đoạn Markdown hiển thị danh sách và xuống dòng. Tiêu đề đã hiển thị trên thẻ được trình bày một lần.

## Kết quả và giới hạn

- **42/42 unit test đạt**, gồm các kiểm tra tải và gỡ tài liệu, lịch sử phiên, điền gợi ý, nguồn hạng 2 qua hai lượt hỏi và hướng dẫn khi thiếu căn cứ.
- **9 tài liệu, 98 đoạn lập chỉ mục**. So sánh với bản trước khi sửa xác nhận văn bản lập chỉ mục và thứ tự, điểm cosine của top 3 trùng khớp trên cả **41 câu** từ hai bộ đánh giá hiện có.
- **0 POST Vilao trong vòng UX**. Trình duyệt dùng phản hồi giả lập cho Hỏi đáp AI, dữ liệu trong kho cho retrieval và bộ chặn HTTP thực. Hai POST đã ghi trong [kết quả V1 trước đó](v1-live.json) là mốc kiểm thử live. Prompt trình bày mới được kiểm tra bằng unit test và phản hồi giả lập.
- Ảnh mobile dùng viewport giả lập của Chrome. Các câu hỏi tiếp theo là gợi ý soạn sẵn cho năm chủ đề trong kho mẫu. Vùng bên phải trên desktop cuộn trong thẻ khi đoạn trích dài.
