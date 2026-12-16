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
