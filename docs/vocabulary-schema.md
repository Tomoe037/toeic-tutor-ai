# Kiến trúc Dữ liệu Từ vựng Có Cấu trúc (Structured Vocabulary Schema) — V1.4 Phase C

## 1. Nguyên tắc Kiến trúc (Source of Truth vs RAG Artifact)
- **Source of Truth (JSON):** Lưu tại `knowledge/vocabulary/*.json` (KHÔNG đưa vào thư mục `data/` của RAG).
  - `topics.json`: Danh mục 20 chủ đề TOEIC (`T01`–`T20`).
  - `lexemes.json`: Danh sách headwords duy nhất (mỗi entry gồm `lexeme_id`, `headword`, `lemma`, `pos`, `senses[]`, `topic_ids[]`, `verification_status`, `source_ids[]`).
  - `word_families.json`: Nhóm họ từ (noun/verb/adj/adv) kèm vị trí câu và bẫy TOEIC.
  - `collocations.json`: Cụm từ cố định (Verb+Noun, Adj+Noun, Verb+Prep, Adj+Prep, Noun+Prep, Verb patterns) liên kết `lexeme_id`.
  - `confusing_words.json`: Nhóm từ dễ nhầm kèm khác biệt cốt lõi và ví dụ đối chiếu.
  - `paraphrases.json`: Cặp paraphrase TOEIC Listening/Reading Part 7 kèm điều kiện ngữ cảnh.
  - `sources.json`: Provenance nguồn từ điển công khai (Cambridge, Oxford Learner's, British Council, Merriam-Webster).
- **RAG Representation (Generated Markdown):** Sinh tự động, xác định và idempotent bằng `evaluation/generate_vocab_markdown.py` ra `data/39..45`. Mỗi section `##` được kiểm soát ≤ 140 từ để giữ nguyên vẹn 1 chunk.
- **Practice Dataset:** Lưu riêng tại `evaluation/practice-v14c-vocabulary.json` — tuyệt đối không đưa answer key vào `data/`.

## 2. Quy tắc Chống Trùng lặp (Deduplication)
1. **Khóa định danh từ đơn:** `(lemma.lower(), pos.lower())`. Một từ đơn xuất hiện ở nhiều chủ đề **không tạo bản ghi trùng** mà chỉ thêm `topic_id` vào `topic_ids[]` hoặc thêm `sense` mới vào `senses[]` nếu nghĩa thực sự khác (ví dụ: `charge` động từ tính phí vs danh từ khoản phí; `address` địa chỉ vs động từ giải quyết vấn đề).
2. **Bảo toàn Collocations & Patterns:** Không bao giờ loại bỏ collocation mới chỉ vì headword đã tồn tại (ví dụ `apply` vẫn giữ đầy đủ `apply for a job`, `apply for a refund`, `apply to a company`, `apply a discount`).
3. **Sẵn sàng Import/Export & Database:** Cấu trúc JSON phẳng với stable ID (`LEX-*`, `COL-*`, `WF-*`, `CW-*`, `PARA-*`) cho phép nhập/xuất Excel/CSV cá nhân và chuyển sang SQLite/PostgreSQL ở các phiên bản sau mà không đổi ID.
