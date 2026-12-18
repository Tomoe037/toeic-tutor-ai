# Hướng dẫn Biên soạn Học liệu RAG — TOEIC Tutor AI (V1.4)

## 1. Mục tiêu sư phạm
- Đối tượng: Người Việt học tiếng Anh từ cơ bản đến luyện thi TOEIC.
- Giải thích bằng tiếng Việt tự nhiên, rõ ràng; giữ thuật ngữ tiếng Anh kèm giải nghĩa khi cần.
- **Không dùng khẳng định tuyệt đối khi có ngoại lệ** (ví dụ: không nói *"sau `to` luôn là V0"*, không nói *"a/an chỉ phụ thuộc chữ cái đầu"*).
- **Không sao chép giáo trình bản quyền hoặc đề ETS thương mại**; tự biên soạn lời giải thích và ví dụ mới.

## 2. Cấu trúc Markdown tương thích `retriever.py`
`retriever.py` tách section theo heading Markdown (`^#{1,6} `) và tách chunk theo giới hạn ~150 từ (`overlap=25`). Do đó:
- Mỗi mục kiến thức dùng `## <Tiêu đề rõ nghĩa>` và dài khoảng **90–145 từ** để giữ trọn **quy tắc + điều kiện + ví dụ đúng/sai + ngoại lệ** trong cùng 1 chunk, tránh bị cắt rời.
- Không nhồi từ khóa (keyword stuffing) gây nhiễu TF-IDF.
- Không đưa đáp án bài tập (answer key) hoặc metadata kỹ thuật vào thư mục `data/`.

## 3. Lưu nguồn gốc (Provenance)
Mọi tài liệu mới trong `data/21..25` phải được khai báo trong `evaluation/knowledge-manifest.json` với `knowledge_id`, `filename`, `topic`, `verification_status` và nguồn chính thống (Cambridge Dictionary Grammar, British Council LearnEnglish, Purdue OWL, Oxford Learner's Dictionaries).
