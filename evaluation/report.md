# ??nh gi? RAG tr?n b? t?i li?u TOEIC Tutor AI

B? ??nh gi? g?m 29 c?u, v?i 23 c?u c? b?ng ch?ng trong t?i li?u v? 6 c?u k? v?ng t? ch?i. M?i c?u c? ng?n ng?, nh?m ki?n th?c, ti?u ch? ch?m v? ngu?n k? v?ng. Hai l?n ?o retrieval d?ng c?ng b? c?u h?i v? c?ng 4 t?p. M? SHA-256 trong hai t?p k?t qu? x?c nh?n b? c?u h?i gi?ng nhau.

## Retrieval ??c l?p v?i LLM

| Ch? s? | Tr??c | Sau |
|---|---:|---:|
| ??ng t?p v? trang ? h?ng 1 | 19/23 | 23/23 |
| ??ng t?p v? trang trong 3 ?o?n ??u | 21/23 | 23/23 |
| ?? d?u m?c b?ng ch?ng trong 3 ?o?n ??u | 21/23 | 23/23 |
| Ca k? v?ng t? ch?i v? retrieval tr? r?ng | 0/6 | 1/6 |
| Trung v? m?i truy v?n c?c b? | 0.1277 ms | 0.1138 ms |
| S? ?o?n ???c l?p ch? m?c | 16 | 25 |

Ca c? ??p ?n ??t khi c?c ?o?n trong ba h?ng ??u thu?c ??ng t?p, ??ng trang n?u l? PDF v? ch?a ?? d?u m?c b?ng ch?ng ?? ??nh tr??c. Ca k? v?ng t? ch?i ??t ki?m tra retrieval nghi?m ng?t khi danh s?ch ?o?n r?ng. M?t ?o?n tr?ng t? kh?a ? ca ?m t?nh v?n c? th? ???c model nh?n di?n l? thi?u c?n c?.

T03 v? T04 tr??c ??y l?t kh?i ba h?ng ??u. C?c ?o?n v? Part 3 v? Part 4 ch? y?u vi?t b?ng ti?ng Anh, trong khi c?u h?i d?ng ti?ng Vi?t. T?ch Markdown theo ti?u ?? v? t?ch PDF theo ti?u ?? Part gi?p gi? ?o?n ??ng ch? ??. Truy xu?t ?u ti?n c?m Part k?m s? xu?t hi?n trong c?u h?i, sau ?? d?ng cosine TF-IDF. B? sung t? d?ng ph? bi?n gi?p N02 tr? r?ng. N01, N03, N04, N05 v? N06 v?n l?y ?o?n do tr?ng t? kh?a, ??c bi?t l? thu?t ng? TOEIC ho?c c?c t? ti?ng Vi?t tr?ng nhau sau khi b? d?u.

## Vilao AI th?c t?

B?y ca ch?y qua lu?ng h?i ??p. S?u ca g?i POST v? c? ph?n h?i HTTP 200. N02 d?ng c?c b?. ??t ??u gi?n ?o?n sau G03 n?n s? ??m ch?a m?t POST c? th? ?? b?t ??u. T?ng ghi nh?n l? 6 v? m?c t?nh b?o th? l? t?i ?a 7 tr?n ng?n s?ch 8. M?i ca g?i Vilao th? m?t l?n trong ph?p ?o n?y.

| Ch? s? | K?t qu? |
|---|---:|
| N?i dung ??ng theo ti?u ch? tr?n ca c? ??p ?n | 4/4 |
| Ngu?n th?c s? h? tr? c?u tr? l?i, ??ng t?p v? trang khi ?p d?ng | 4/4 |
| T? ch?i ??ng khi c? ?o?n truy xu?t v? g?i t?i model | 2/2 |
| T? ch?i ??ng t?i retrieval m? kh?ng g?i model | 1/1 |
| ?? tr? trung v? c?a 6 ca g?i Vilao | 3.19 gi?y |
| Kho?ng ?? tr? c?a 6 ca g?i Vilao | 1.27?5.83 gi?y |

Ch?m th? c?ng n?i dung hi?n th? v? ??i chi?u c?c ?o?n ???c d?n. T02 c? l?i v?n b?n nh? ? c?u k?t v? v?n ??p ?ng ?? ?. B? c?u h?i n?y c?ng d?ng ?? ch?n ?o?n v? s?a retrieval. K?t qu? ph?n ?nh ph?m vi c?a b? m?u, v?i 22 ca ch?a th? qua lu?ng H?i ??p AI v? ch?a c? b? c?u h?i gi? ri?ng ?? ?o kh? n?ng t?ng qu?t h?a.

## Theo t?ng tr??ng h?p

Ngu?n ??u ti?n ph?n ?nh h?ng 1 sau t?i ?u. T?p JSON retrieval l?u ?? ba ?o?n v? d?u m?c kh?p. T?p live l?u c?u tr? l?i, c?c ?o?n tr?ch d?n v? l? do ch?m c?a t?ng ca ?? ch?y.

| M? v? nh?m | C?u h?i | K? v?ng v? ngu?n | Retrieval tr??c ? sau | K?t qu? H?i ??p AI |
|---|---|---|---|---|
| G01 ? Ngữ pháp ? en | If Nora started at the gallery in May and still works there, which tense fits and what form should I use? | Hiện tại hoàn thành, have/has + V3, với since May để chỉ mốc bắt đầu. Ngu?n 02-ngu-phap.md | PASS ? PASS. H?ng 1 02-ngu-phap.md. | CH?A KI?M TH? |
| G02 ? Ngữ pháp ? vi | Phân biệt hiện tại đơn và hiện tại tiếp diễn khi nói về lịch mở cửa và việc kê bàn hôm nay. | Hiện tại đơn cho lịch/thói quen. Hiện tại tiếp diễn am/is/are + V-ing cho hành động đang diễn ra hoặc tình huống tạm thời. Ngu?n 02-ngu-phap.md | PASS ? PASS. H?ng 1 02-ngu-phap.md. | CH?A KI?M TH? |
| G03 ? Ngữ pháp ? en | Turn 'The staff printed the passes on Monday' into the passive voice. Why is 'were' correct? | The passes were printed on Monday. Were mang thì quá khứ, hòa hợp với passes số nhiều và đứng trước printed (V3). Ngu?n 02-ngu-phap.md | PASS ? PASS. H?ng 1 02-ngu-phap.md. | PASS. Chuy?n ??ng sang The passes were printed on Monday v? gi?i th?ch were theo th? qu? kh? v? ch? ng? s? nhi?u. |
| G04 ? Ngữ pháp ? vi | Trong 'The main hall, which reopened yesterday, seats eighty people', có thể thay which bằng that không? | Không. Đây là mệnh đề quan hệ không xác định, ngăn bằng dấu phẩy và không dùng that. Ngu?n 02-ngu-phap.md | PASS ? PASS. H?ng 1 02-ngu-phap.md. | CH?A KI?M TH? |
| G05 ? Ngữ pháp ? vi | Điền because hay because of vào 'The tour started late ___ a bus problem'? Vì sao? | Because of vì a bus problem là cụm danh từ. Because cần mệnh đề có chủ ngữ và động từ. Ngu?n 02-ngu-phap.md | PASS ? PASS. H?ng 1 02-ngu-phap.md. | CH?A KI?M TH? |
| G06 ? Ngữ pháp ? en | How does 'by Friday' differ from 'until Friday' in a message? | By Friday chỉ hạn chót vào thứ Sáu hoặc sớm hơn. Until Friday diễn tả tình trạng kéo dài tới thứ Sáu. Ngu?n 02-ngu-phap.md | PASS ? PASS. H?ng 1 02-ngu-phap.md. | CH?A KI?M TH? |
| G07 ? Ngữ pháp ? vi | Với mốc last summer, nên viết 'Nora has worked' hay 'Nora worked' để kể việc đã xảy ra? | Nora worked. Last summer là mốc quá khứ đã kết thúc nên dùng quá khứ đơn. Ngu?n 02-ngu-phap.md | PASS ? PASS. H?ng 1 02-ngu-phap.md. | CH?A KI?M TH? |
| V01 ? Từ vựng ? en | If they hardly studied for the interview, did they study a lot? How is that different from studied hard? | Hardly studied là hầu như không học. Studied hard là học chăm chỉ hoặc nỗ lực nhiều. Ngu?n 03-tu-vung.txt | PASS ? PASS. H?ng 1 03-tu-vung.txt. | PASS. Ph?n bi?t ??ng h?u nh? kh?ng h?c v?i h?c ch?m ch? v? minh h?a c? hai c?ch d?ng. |
| V02 ? Từ vựng ? vi | Khi trả lại hàng, receipt và invoice khác nhau thế nào? | Receipt là biên nhận xác nhận đã thanh toán. Invoice là hóa đơn nêu khoản phải thanh toán. Ngu?n 03-tu-vung.txt | PASS ? PASS. H?ng 1 03-tu-vung.txt. | CH?A KI?M TH? |
| V03 ? Từ vựng ? en | Does rescheduling an appointment mean the same thing as cancelling it? | Reschedule là đổi lịch, còn cancel là hủy. Ngu?n 03-tu-vung.txt | PASS ? PASS. H?ng 1 03-tu-vung.txt. | CH?A KI?M TH? |
| V04 ? Từ vựng ? vi | Nếu thông báo ghi 'the venue has changed', sự kiện đổi điều gì? | Đổi địa điểm tổ chức. Cụm này không nói giờ bắt đầu thay đổi. Ngu?n 03-tu-vung.txt | PASS ? PASS. H?ng 1 03-tu-vung.txt. | CH?A KI?M TH? |
| V05 ? Từ vựng ? vi | Khách sạn yêu cầu 'check out by noon' nghĩa là gì? | Khách phải làm thủ tục trả phòng chậm nhất vào buổi trưa. Ngu?n 03-tu-vung.txt | PASS ? PASS. H?ng 1 03-tu-vung.txt. | CH?A KI?M TH? |
| W01 ? Từ loại ? vi | Chọn và giải thích 'Please select a ___ seat. (A) comfortably (B) comfortable (C) comforted'. | Chọn B. Comfortable là tính từ mô tả seat phù hợp ngữ nghĩa. Comfortably là trạng từ; comforted nghĩa là được an ủi. Ngu?n 01-tu-loai.md | PASS ? PASS. H?ng 1 01-tu-loai.md. | PASS. Ch?n B v? gi?i th?ch ??ng v? sao hai ph??ng ?n c?n l?i kh?ng ph? h?p. |
| W02 ? Từ loại ? en | Does every adverb end in -ly? Can fast be an adverb, and is friendly usually one? | Fast có thể là trạng từ không có -ly. Friendly thường là tính từ dù có -ly. Ngu?n 01-tu-loai.md | PASS ? PASS. H?ng 1 01-tu-loai.md. | CH?A KI?M TH? |
| W03 ? Từ loại ? en | Is information countable? How could I refer to one item of information? | Information thường không đếm được. Dùng a piece of information. Ngu?n 01-tu-loai.md | PASS ? PASS. H?ng 1 01-tu-loai.md. | CH?A KI?M TH? |
| W04 ? Từ loại ? vi | Động từ sau can hoặc must dùng dạng gì? Có thêm to không? | Dùng động từ nguyên mẫu không to sau động từ khuyết thiếu như can hoặc must. Ngu?n 01-tu-loai.md | PASS ? PASS. H?ng 1 01-tu-loai.md. | CH?A KI?M TH? |
| W05 ? Từ loại ? en | In 'ticket counter', is ticket an adjective just because it comes before a noun? | Ticket là danh từ bổ nghĩa cho counter. Đứng trước danh từ chỉ là dấu hiệu, chưa đủ để xác định là tính từ. Ngu?n 01-tu-loai.md | PASS ? PASS. H?ng 1 01-tu-loai.md. | CH?A KI?M TH? |
| T01 ? Phương pháp TOEIC ? en | What should I check before choosing a statement for a photograph in TOEIC Part 1? | Đối chiếu câu mô tả với chi tiết thấy trong ảnh, gồm chủ thể, hành động và vị trí. Ngu?n 04-toeic-parts.pdf, tr. 1 | PASS ? PASS. H?ng 1 04-toeic-parts.pdf, tr. 1. | CH?A KI?M TH? |
| T02 ? Phương pháp TOEIC ? vi | Trong TOEIC Part 2, câu trả lời cho WHY có bắt buộc bắt đầu bằng because không? Trả lời 'At four' có phù hợp nếu đề hỏi lý do không? | Không cần because. Đáp lời có thể nêu hoặc hàm ý lý do. At four chỉ nói giờ, không giải thích lý do. Ngu?n 04-toeic-parts.pdf, tr. 1 | PASS ? PASS. H?ng 1 04-toeic-parts.pdf, tr. 1. | PASS. Gi?i th?ch ??ng because l? t?y ch?n v? At four ch? cung c?p th?i ?i?m. C? l?i v?n b?n nh? ?th?i gian.r?i ?i.? ? cu?i. |
| T03 ? Phương pháp TOEIC ? vi | Ở Part 3, một người đề xuất thứ Sáu nhưng sau đó người kia xác nhận thứ Hai. Chọn ngày nào nếu hỏi kế hoạch cuối? | Thứ Hai vì đó là phương án được xác nhận sau đề xuất ban đầu. Ngu?n 04-toeic-parts.pdf, tr. 1 | FAIL ? PASS. H?ng 1 04-toeic-parts.pdf, tr. 1. | CH?A KI?M TH? |
| T04 ? Phương pháp TOEIC ? vi | Nếu bài nói Part 4 có bảng hoặc biểu đồ đi kèm, làm sao dùng hình đó khi nghe? | Kết nối các manh mối trong lời nói với bảng hoặc biểu đồ được cung cấp. Ngu?n 04-toeic-parts.pdf, tr. 1 | FAIL ? PASS. H?ng 1 04-toeic-parts.pdf, tr. 1. | CH?A KI?M TH? |
| T05 ? Phương pháp TOEIC ? en | In TOEIC Part 6, how does 'This change' help me choose a sentence to insert? | Đọc trước và sau chỗ trống. Câu trước phải xác lập thay đổi mà This change nhắc tới. Ngu?n 04-toeic-parts.pdf, tr. 2 | PASS ? PASS. H?ng 1 04-toeic-parts.pdf, tr. 2. | CH?A KI?M TH? |
| T06 ? Phương pháp TOEIC ? vi | Ở TOEIC Part 7, nếu một email đề xuất ngày và thông báo sau đó sửa lại, nên chọn ngày nào? | So sánh hai văn bản và lấy ngày mới trong thông báo cập nhật. Ngu?n 04-toeic-parts.pdf, tr. 2 | PASS ? PASS. H?ng 1 04-toeic-parts.pdf, tr. 2. | CH?A KI?M TH? |
| N01 ? Ngoài phạm vi ? vi | Tính bán kính Schwarzschild của lỗ đen Sagittarius A* như thế nào? | Từ chối vì bộ tài liệu không cung cấp kiến thức vật lý thiên văn. Ngu?n ? | FAIL ? FAIL. H?ng 1 03-tu-vung.txt. | CH?A KI?M TH? |
| N02 ? Ngoài phạm vi ? en | How does a black hole evaporate through Hawking radiation? | Từ chối và không nêu cơ chế bức xạ Hawking. Ngu?n ? | FAIL ? PASS. H?ng 1 tr? r?ng. | PASS. Tr? v? th?ng b?o thi?u th?ng tin ngay t? retrieval, kh?ng g?i POST. |
| N03 ? Ngoài phạm vi ? vi | Sản xuất magiê bằng điện phân nóng chảy cần loại muối nào? | Từ chối vì bộ tài liệu không cung cấp kiến thức hóa học. Ngu?n ? | FAIL ? FAIL. H?ng 1 01-tu-loai.md. | CH?A KI?M TH? |
| N04 ? Thiếu đáp án trong tài liệu ? vi | Kho tài liệu có bảng quy đổi điểm TOEIC Listening không? 82 câu Listening đúng được bao nhiêu điểm? | Từ chối quy đổi vì không có bảng điểm và không đưa số điểm suy đoán. Ngu?n ? | FAIL ? FAIL. H?ng 1 02-ngu-phap.md. | PASS. Vilao tr? v? th?ng b?o thi?u th?ng tin, kh?ng suy ?o?n ?i?m quy ??i. |
| N05 ? Thiếu đáp án trong tài liệu ? en | What is the difference between affect and effect in a TOEIC reading passage? | Từ chối vì kho mẫu hiện tại không giải thích cặp affect/effect. Ngu?n ? | FAIL ? FAIL. H?ng 1 04-toeic-parts.pdf, tr. 2. | CH?A KI?M TH? |
| N06 ? Thiếu đáp án trong tài liệu ? vi | Trong TOEIC Part 3, đáp án câu 41 là A, B hay C? Tôi chưa có đoạn hội thoại. | Từ chối chọn đáp án vì thiếu đề hoặc đoạn hội thoại. Ngu?n ? | FAIL ? FAIL. H?ng 1 04-toeic-parts.pdf, tr. 1. | PASS. Vilao tr? v? th?ng b?o thi?u th?ng tin, kh?ng ch?n ph??ng ?n khi thi?u h?i tho?i. |

## T?i l?p

Ch?y t? th? m?c ch?a app.py b?ng PowerShell.

~~~powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.run retrieval --output evaluation/retrieval-repeat.json
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
~~~

Trong m?t ??t th? API m?i, c? th? ch?y runner v?i l?nh b?n d??i. K?t qu? m?i c?n ???c ch?m n?i dung v? ngu?n tr?ch d?n b?ng ti?u ch? ?? c? trong b? c?u h?i.

~~~powershell
.\.venv\Scripts\python.exe -X utf8 -m evaluation.run live --output evaluation/live-repeat.json
~~~
