# Hướng dẫn làm việc trong repo

- Dự án này là TOEIC Tutor AI độc lập.
- Đọc `PROJECT_STATUS.md` khi bắt đầu. Cập nhật tệp khi kết thúc mỗi bước với kết quả đã kiểm tra, việc còn vướng và đường dẫn báo cáo.
- Làm đúng bước người dùng yêu cầu. Dừng sau khi báo cáo và chờ yêu cầu trước khi chuyển bước.
- Ghi riêng kết quả retrieval, kiểm thử giả lập và API thật. Chỉ đánh dấu hoàn thành những việc đã xác minh.
- Vision OCR chỉ chạy khi người dùng chủ động yêu cầu (opt-in); không tự động gửi ảnh khi upload hoặc khi Streamlit rerun.
- Dữ liệu ảnh, kết quả OCR và cache Vision phải tách riêng theo phiên (session-local), không dùng cache chia sẻ toàn cục và phải xóa khi người dùng xóa tệp.
- Không tự động ghi đè chỉnh sửa thủ công của người dùng bằng kết quả AI.
- Không sử dụng đáp án do AI đề xuất làm đáp án chuẩn mặc định để chấm điểm.
