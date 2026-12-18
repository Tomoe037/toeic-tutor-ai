"""Exercise attachment and review controls for the existing chat."""

import base64
import logging
import re
from collections import Counter
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from hashlib import sha256
from html import escape
from pathlib import Path
from io import BytesIO

from PIL import Image

import streamlit as st

from grading import ambiguous_reference, exercise_text, missing_context, summary, score_line
from hybrid_ocr import (
    STATUS_PROCESSING_ERROR,
    STATUS_READY,
    SessionVisionCache,
    apply_vision_to_question,
    make_vision_cache_key,
    merge_tesseract_and_vision,
)
from llm import get_config
from solver import Sheet, Solution, intent, requested_ids, run_solver, student_choices, select_questions, solve_questions
from vision_ocr import (
    FatalVisionAPIError,
    VisionClient,
    build_question_crops,
    needs_passage_visual,
)
from worksheets import BLANK, LETTERS, MAX_MB, UNKNOWN, extract_pages, parse_questions


AI_UNAVAILABLE = "Dịch vụ AI tạm thời không khả dụng. Vui lòng thử lại sau."


def log_ai_error(error):
    # Never put request bodies, file names or provider response text into the log.
    status = re.match(r"HTTP (\d{3})\b", str(error))
    code = status[1] if status else type(error).__name__
    note = " (check billing)" if code in ("402", "423") else ""
    logging.getLogger(__name__).warning("AI request failed: %s%s", code, note)


@dataclass
class Draft:
    identity: tuple
    pages: list
    request: str = ""
    failure: str = ""
    completed: Solution | None = None


def clear_attachment():
    st.session_state.pop("worksheet_pages", None)
    st.session_state.pop("vision_cache", None)
    st.session_state.pop("vision_applied", None)
    # A fresh uploader key also removes the file from the browser.
    st.session_state.upload_version = st.session_state.get("upload_version", 0) + 1


def composer(conversation_id, placeholder, allow_file):
    # chat_input(accept_file=True) exposes a file only on submit. Use a sibling
    # uploader so recognition can start as soon as transfer finishes.
    if not allow_file:
        st.session_state.pop("worksheet_pages", None)
        return None, (st.chat_input(placeholder, key="question") or "").strip()
    version = st.session_state.get("upload_version", 0)
    with st.bottom:
        with st.container(key="composer", horizontal=True, vertical_alignment="bottom", gap="small"):
            with st.container(key="paperclip", width=44):
                upload = st.file_uploader(
                    "Đính kèm PDF hoặc ảnh", type=["pdf", "jpg", "jpeg", "png"],
                    max_upload_size=MAX_MB, label_visibility="collapsed",
                    key=f"attach_{conversation_id}_{version}",
                )
            if upload:
                placeholder = "Giải đề hoặc chấm bài…"
            request = st.chat_input(placeholder, key="question")
    if not upload:
        st.session_state.pop("worksheet_pages", None)
    return upload, (request or "").strip()


def read_attachment(upload, conversation_id):
    data = upload.getvalue()
    identity = (conversation_id, sha256(data).hexdigest(), Path(upload.name).suffix.lower())
    draft = st.session_state.get("worksheet_pages")
    if draft and draft.identity == identity:
        return draft
    progress = st.empty()

    def update(number, count, phase):
        progress.progress((number - 1) / count, text=f"{phase} {number}/{count}")

    draft = Draft(identity, [])
    try:
        draft.pages = extract_pages(upload.name, data, update)
    except ValueError as exc:
        draft.failure = str(exc)
    except Exception:
        draft.failure = "Không đọc được tệp. Hãy kiểm tra định dạng hoặc xuất lại tệp."
    finally:
        progress.empty()
    st.session_state.worksheet_pages = draft
    return draft


def attachment_card(upload, draft):
    size = upload.size
    label = f"{size / 1024:.1f} KB" if size < 1024**2 else f"{size / 1024**2:.1f} MB"
    scanned = sum(page.method == "OCR" for page in draft.pages)
    status = "OCR hoàn tất" if scanned else "Đã đọc văn bản"
    detail = "Không đọc được" if draft.failure else f"{len(draft.pages)} trang · {status}"
    with st.container(key="attachment", horizontal=True, vertical_alignment="center", gap="small"):
        st.html(f'<div class="desk-file"><strong>{escape(upload.name)}</strong>'
                f'<span>{label} · {detail}</span></div>')
        st.button("Xóa tệp", key="remove_attachment", icon=":material/close:",
                  type="tertiary", on_click=clear_attachment)


def edited_page(page, value):
    """A correction must not silence warnings on other questions."""
    if value == page.text:
        return page
    before, after = page.text.splitlines(), value.splitlines()
    lines = [None] * len(after)
    if len(page.lines) == len(before):
        for old, new, count in SequenceMatcher(None, before, after).get_matching_blocks():
            lines[new:new + count] = page.lines[old:old + count]
    return replace(page, text=value, words=[], lines=lines)


def review_pages(pages, prefix):
    corrected = []
    with st.expander("Xem và chỉnh sửa nội dung nhận dạng", expanded=False):
        for page in pages:
            value = st.text_area(f"Trang {page.number} · {page.method}", value=page.text,
                                 height=160, key=f"{prefix}_page{page.number}", max_chars=30000)
            if page.original and page.original != page.text:
                with st.expander(f"Bản nhận dạng gốc · Trang {page.number}"):
                    st.text(page.original)
            corrected.append(edited_page(page, value))
    return corrected


def show_region(q, pages):
    for n, box in q.regions.items():
        page = pages[n - 1]
        if not page.preview or not page.size:
            continue
        with Image.open(BytesIO(base64.b64decode(page.preview))) as image:
            sx, sy = image.width / page.size[0], image.height / page.size[1]
            x, y, right, bottom = box
            crop = image.crop((max(0, int(x*sx) - 10), max(0, int(y*sy) - 6),
                               min(image.width, int(right*sx) + 10), min(image.height, int(bottom*sy) + 6)))
            st.image(crop, caption=f"Trang {n} · Vùng đề gốc", width="stretch")


def _get_vision_cache() -> SessionVisionCache:
    cache = st.session_state.get("vision_cache")
    if not isinstance(cache, SessionVisionCache):
        cache = SessionVisionCache()
        st.session_state.vision_cache = cache
    return cache


def _run_opt_in_vision(selected_questions, upload_bytes, pages, file_hash, draft):
    """Run opt-in Vision OCR sequentially on user-selected flagged questions."""
    cache = _get_vision_cache()
    config = get_config()
    client = VisionClient(config=config, max_posts=max(1, len(selected_questions)))
    applied_map = st.session_state.setdefault("vision_applied", {})
    bar = st.empty()
    recovered = 0
    still_confirm = 0
    stopped_fatal = False

    try:
        total = len(selected_questions)
        for idx, q in enumerate(selected_questions, 1):
            label = "Chưa rõ số" if q.question_id.startswith("?") else f"Câu {q.question_id}"
            bar.progress((idx - 1) / total, text=f"Đang cải thiện nhận dạng {label} ({idx}/{total})…")
            if cache.is_manually_edited(q.question_id):
                continue
            crops = build_question_crops(upload_bytes, pages, q, dpi=180)
            if not crops:
                still_confirm += 1
                continue
            clarity_failures = [c for c in crops if not c["clarity_ok"]]
            tess_dict = {
                "question_id": q.question_id,
                "page_number": q.page_number,
                "recognition_status": q.recognition_status,
                "question_text": q.question_text,
                "options": dict(q.options),
            }
            need_vis = needs_passage_visual(q)
            if clarity_failures:
                hyb = merge_tesseract_and_vision(
                    tess_dict,
                    None,
                    requires_underlined_span=need_vis,
                    vision_validation_errors=[f"clarity_failed:{c['clarity_reason']}" for c in clarity_failures],
                )
                still_confirm += 1
                applied_map[(file_hash, q.question_id)] = hyb
                continue

            crop_rects = [(c["page_number"], c["rect_pt"]) for c in crops]
            cache_key = make_vision_cache_key(file_hash, crop_rects, config.model)
            hyb = cache.get(cache_key)
            if hyb is None:
                images_to_send = [(c["page_number"], c["image"]) for c in crops]
                instruction = (
                    f"Transcribe ONLY the target exam question (page {q.page_number}) verbatim into JSON. "
                    "Keep exact question number, stem, A-D options, digits, dates, and underlined spans. "
                    "Do NOT solve or guess obscured characters; list obscured parts in 'unreadable_regions'."
                )
                try:
                    rec = client.transcribe_images(
                        images_to_send,
                        label=f"ui_{q.question_id}",
                        user_instruction=instruction,
                        max_tokens=1024,
                        img_format="JPEG",
                        adaptive_max_bytes=95_000,
                    )
                except FatalVisionAPIError as exc:
                    log_ai_error(exc)
                    stopped_fatal = True
                    break
                except Exception as exc:
                    log_ai_error(exc)
                    still_confirm += 1
                    continue

                hyb = merge_tesseract_and_vision(
                    tess_dict,
                    rec.get("validated"),
                    is_verified_clean=False,
                    requires_underlined_span=need_vis,
                    vision_validation_errors=rec.get("validation_errors")
                    or ([rec["error"]] if rec.get("error") else None),
                )
                if hyb.get("status") != STATUS_PROCESSING_ERROR:
                    cache.put(cache_key, hyb)

            applied_map[(file_hash, q.question_id)] = hyb
            if hyb.get("status") == STATUS_READY:
                recovered += 1
                draft.completed = None
            else:
                still_confirm += 1
    finally:
        bar.empty()

    if stopped_fatal:
        st.warning(f"{AI_UNAVAILABLE} Các câu đã khôi phục ({recovered}) vẫn được giữ lại.")
    else:
        st.info(
            f"Đã xử lý {recovered + still_confirm} câu · "
            f"Khôi phục {recovered} câu · Còn {still_confirm} câu cần xác nhận."
        )


def opt_in_vision_panel(questions, upload, pages, file_hash, prefix, draft):
    """Compact opt-in Vision OCR panel shown only when flagged OCR questions exist."""
    applied_map = st.session_state.get("vision_applied") or {}
    cache = _get_vision_cache()
    # Apply any previously accepted Vision results for this file (never overwriting manual edits)
    for q in questions:
        hyb = applied_map.get((file_hash, q.question_id))
        if hyb and hyb.get("status") == STATUS_READY:
            apply_vision_to_question(q, hyb, manually_edited=cache.is_manually_edited(q.question_id))

    flagged = [q for q in questions if q.recognition_status != UNKNOWN and q.regions]
    if not flagged:
        return

    with st.container(border=True):
        st.markdown(f"**Có {len(flagged)} câu cần kiểm tra lại nội dung.**")
        st.caption("Ứng dụng sẽ gửi các vùng ảnh đã chọn đến dịch vụ AI để nhận dạng lại.")
        options = [q.question_id for q in flagged]
        labels = {
            q.question_id: ("Chưa rõ số" if q.question_id.startswith("?") else f"Câu {q.question_id}")
            + f" (Trang {q.page_number})"
            for q in flagged
        }
        chosen_ids = st.multiselect(
            "Chọn câu muốn cải thiện bằng AI",
            options=options,
            default=options[: min(3, len(options))],
            format_func=lambda qid: labels[qid],
            key=f"{prefix}_vision_select",
        )
        if st.button("Cải thiện nhận dạng bằng AI", key=f"{prefix}_vision_run", disabled=not chosen_ids):
            selected = [q for q in flagged if q.question_id in chosen_ids]
            _run_opt_in_vision(selected, upload.getvalue(), pages, file_hash, draft)
            for q in selected:
                hyb = (st.session_state.get("vision_applied") or {}).get((file_hash, q.question_id))
                if hyb and hyb.get("status") == STATUS_READY:
                    apply_vision_to_question(q, hyb, manually_edited=cache.is_manually_edited(q.question_id))


def review_issues(questions, prefix, pages):
    counts = Counter(q.question_id for q in questions)
    issues = {q.question_id for q in questions if counts[q.question_id] > 1 or q.recognition_status != UNKNOWN}
    if not issues:
        return questions
    with st.expander("Danh sách câu cần kiểm tra", expanded=False):
        return review_groups(questions, prefix, pages)


def review_groups(questions, prefix, pages):
    """Exclude only ambiguous items, with a local review for each affected ID."""
    groups = {}
    for q in questions:
        groups.setdefault(q.question_id, []).append(q)
    ready = []
    for qid, group in groups.items():
        q = group[0]
        if len(group) == 1 and q.recognition_status == UNKNOWN:
            ready.append(q)
            continue
        if ambiguous_reference(q):
            issue = "Cần xác định cụm từ được hỏi"
        elif qid.startswith("?"):
            issue = "thiếu số câu"
        elif len(group) > 1:
            issue = "trùng số câu"
        elif q.recognition_status == "Thứ tự lựa chọn chưa rõ":
            issue = "lựa chọn chưa rõ"
        elif q.repeated_options:
            issue = "trùng lựa chọn"
        elif q.recognition_status == "Thiếu đề hoặc lựa chọn":
            issue = "thiếu lựa chọn" if q.question_text else "thiếu đề bài"
        else:
            issue = q.recognition_status
        revision = sha256(str([exercise_text(item) for item in group]).encode()).hexdigest()[:12]
        key = f"{prefix}_{qid}_{revision}"
        label = "Chưa rõ số" if qid.startswith("?") else f"Câu {qid}"
        with st.expander(f"{label} · Trang {q.page_number} · {issue}"):
            if qid.startswith("?"):
                show_region(q, pages)
                st.caption("Đối chiếu ảnh và sửa số trong phần nội dung nhận dạng ở trên.")
                continue
            if len(group) > 1:
                index = st.selectbox("Chọn bản đúng", range(len(group)), index=None,
                                     format_func=lambda i: f"Bản {i + 1} · Trang {group[i].page_number}",
                                     key=f"{key}_copy", placeholder="Tạm bỏ qua")
                if index is None:
                    for i, item in enumerate(group, 1):
                        show_region(item, pages)
                        st.text(f"Bản {i} · Trang {item.page_number}\n{exercise_text(item)}")
                    continue
                q = group[index]
                key += f"_{index}"
            show_region(q, pages)
            if q.review_tokens:
                st.text("Kiểm tra chữ " + ", ".join(q.review_tokens[:6]))
            stem = st.text_area("Đề bài", q.question_text, key=f"{key}_stem")
            options = {}
            for letter in LETTERS:
                text = q.options.get(letter, "")
                if letter in q.repeated_options:
                    st.text(f"{letter} đọc được nhiều lần: {text}")
                    text = ""
                options[letter] = st.text_input(letter, text, key=f"{key}_{letter}").strip()
            if not stem.strip() or not all(options.values()) or len({v.casefold() for v in options.values()}) < 4:
                st.caption("Tạm bỏ qua câu này. Các câu khác vẫn có thể làm tiếp.")
                continue
            if q.recognition_status not in (UNKNOWN, "Thiếu đề hoặc lựa chọn") and not st.checkbox(
                    "Đã đối chiếu nội dung với đề gốc", key=f"{key}_checked"):
                continue
            if ambiguous_reference(replace(q, question_text=stem.strip())):
                st.info("Hãy thay từ được hỏi trong đề bài bằng cả cụm chứa từ gạch chân.")
                continue
            if stem.strip() != q.question_text or options != q.options:
                _get_vision_cache().mark_manual_edit(q.question_id)
            ready.append(replace(q, question_text=stem.strip(), options=options,
                                 repeated_options=set(), recognition_status=UNKNOWN))
    return ready


def review_answer(question, key, supplied=None):
    with st.container(border=True):
        st.markdown(f"**Câu {question.question_id} · Trang {question.page_number}**")
        with st.expander("Xem câu và lựa chọn"):
            st.text(exercise_text(question))
        if question.student_answer:
            st.caption(f"Dấu đọc được có thể là {question.student_answer}. Hãy xác nhận lại.")
        left, right = st.columns(2)
        choices = [UNKNOWN, *LETTERS, BLANK]
        student = left.selectbox("Bài làm của bạn", choices, index=choices.index(supplied or UNKNOWN),
                                 key=f"{key}_student_{supplied}")
        official = right.selectbox("Đáp án chuẩn", ["Chưa có", *LETTERS], key=f"{key}_key")
    if student == UNKNOWN:
        student = None
    if official == "Chưa có":
        official = None
    status = "Đã xác nhận" if student else UNKNOWN
    return replace(question, student_answer=student, recognition_status=status), official


def process(sheet, request, retriever, **kwargs):
    bar = st.empty()
    live_box = st.empty()
    total_ready = len(sheet.questions)
    total_issues = len(sheet.issues)

    def progress(number, total):
        bar.progress((number - 1) / total, text=f"Đang xử lý nhóm {number}/{total}")

    def on_batch(done_grades, batch_num, total_batches):
        done_n = len(done_grades)
        waiting_n = max(0, total_ready - done_n)
        lines = [
            f"**Đang giải đề — {done_n}/{total_ready} câu**",
            f"- {done_n} câu đã hoàn thành · {waiting_n} câu đang chờ"
            + (f" · {total_issues} câu cần bạn xác nhận" if total_issues else ""),
        ]
        for g in done_grades[-6:]:
            ans = f"Đáp án đề xuất: **{g.key}**" if g.key else "Chưa đủ căn cứ"
            lines.append(f"- **Câu {g.question.question_id}:** {ans}")
        live_box.markdown("\n".join(lines))

    try:
        result = run_solver(sheet, request, retriever, progress=progress, on_batch=on_batch, **kwargs)
    finally:
        bar.empty()
        live_box.empty()
    if result.error:
        log_ai_error(result.error)
    return result


def worksheet_form(upload, request, conversation_id, retriever):
    draft = read_attachment(upload, conversation_id)
    attachment_card(upload, draft)
    if draft.failure:
        st.warning(draft.failure)
        return None

    prefix = f"sheet_{conversation_id}_{draft.identity[1][:16]}"
    if request:
        draft.request = request
        draft.completed = None
    try:
        pages = review_pages(draft.pages, prefix)
        questions = parse_questions(pages)
    except ValueError as exc:
        st.warning(str(exc))
        return None

    summary_box = st.empty()
    questions = [replace(q, recognition_status="Từ được hỏi xuất hiện nhiều lần, hãy ghi rõ cụm từ")
                 if q.recognition_status == UNKNOWN and ambiguous_reference(q) else q for q in questions]
    opt_in_vision_panel(questions, upload, pages, draft.identity[1], prefix, draft)
    ready = review_issues(questions, prefix, pages)
    # Report a gap, but never assign the missing number to a real question.
    gaps = []
    for before, after in zip(questions, questions[1:]):
        if before.question_id.isdigit() and after.question_id.isdigit():
            lo, hi = int(before.question_id), int(after.question_id)
            if 1 < hi - lo <= 4:
                gaps.extend(range(lo + 1, hi))
    part = None
    if any(q.part is None for q in ready):
        part = st.selectbox("Phần thi", [None, 5, 6, 7, 0],
                            format_func=lambda n: "Đề tiếng Anh" if n is None else f"Part {n}" if n else "Listening",
                            key=f"{prefix}_part")
    if part == 0:
        st.warning("Bài nghe cần audio hoặc transcript đầy đủ.")
        return None
    ready = [replace(q, part=q.part or part) for q in ready]
    accepted = {q.question_id for q in ready}
    issues = {}
    for q in questions:
        if q.question_id in accepted:
            continue
        label = "Không rõ số câu" if q.question_id.startswith("?") else f"Câu {q.question_id}"
        reason = q.recognition_status if q.recognition_status != UNKNOWN else "Trùng số câu"
        issues[q.question_id] = f"{label} · Trang {q.page_number} · Chưa thể giải. {reason}."
    sheet = Sheet(upload.name, ready, issues, {p.number: p.text for p in pages} if not questions else {})
    if questions:
        label = f"{len(ready)} câu qua kiểm tra sơ bộ · {len(issues)} mục cần kiểm tra"
        if gaps:
            label += " · Kiểm tra khoảng trống ở số " + ", ".join(map(str, gaps))
        summary_box.caption(label)
    else:
        st.warning("Chưa nhận ra câu hỏi. Bạn vẫn có thể yêu cầu dịch hoặc tổng hợp từ vựng.")
    if not draft.request:
        if ready:
            st.write(f'Bạn có thể nhập “Giải câu {ready[0].question_id}”, “Giải hết các câu trong đề” hoặc “Chấm bài giúp tôi”.')
        st.caption("Khi gửi yêu cầu cho AI, nội dung liên quan được xử lý theo nhóm.")
        return None

    st.text(draft.request)
    action = intent(draft.request)
    if not action:
        st.info("Bạn muốn giải đề, chấm bài, dịch đoạn văn hay tổng hợp từ vựng?")
        return None
    selected, warnings = select_questions(sheet, draft.request)
    if not selected and (requested_ids(draft.request) or not sheet.text_pages or action not in ("translate", "vocab")):
        st.warning(warnings[0] if warnings else "Chưa có câu đủ nội dung để giải.")
        return None

    items = None
    use_ai = True
    submitted = bool(request)
    if action == "grade":
        items = []
        supplied = student_choices(draft.request)
        for number, value in supplied.items():
            if number not in accepted or not value:
                st.warning(f"Câu {number} cần kiểm tra lại số câu hoặc lựa chọn.")
        for q in selected:
            revision = sha256(exercise_text(q).encode()).hexdigest()[:12]
            items.append(review_answer(q, f"{prefix}_{q.question_id}_{revision}", supplied.get(q.question_id)))
        if any(q.student_answer is None for q, _ in items):
            st.info("Hãy xác nhận đáp án hoặc chọn Bỏ trống cho từng câu.")
            return None
        use_ai = st.checkbox("Dùng AI chữa bài và đề xuất đáp án còn thiếu", key=f"{prefix}_ai")
        if use_ai:
            st.caption("Các câu và nguồn liên quan sẽ được gửi tới Vilao.")
        else:
            st.caption("Chấm trên máy bằng đáp án chuẩn bạn nhập.")
        submitted = False
        if draft.completed is None or not use_ai:
            submitted = st.button("Xác nhận và chấm bài", type="primary")

    if not submitted and draft.completed is not None and use_ai:
        st.warning(AI_UNAVAILABLE)
        show_partial(draft.completed)
        submitted = st.button("Thử lại", key="retry_sheet")
    elif not submitted and action != "grade":
        submitted = st.button("Tiếp tục với nội dung đã chọn")
    if not submitted:
        return None
    result = process(sheet, draft.request, retriever, items=items, use_ai=use_ai, prior=draft.completed)
    if result.error:
        draft.completed = result
        st.rerun()
    clear_attachment()
    return result


def show_partial(solution):
    if solution.grading:
        st.caption("Kết quả tạm theo đáp án đã có")
        st.write(summary(solution.grades))
    for grade in solution.grades:
        if grade.processed:
            q = grade.question
            st.text(f"Câu {q.question_id} · Trang {q.page_number} · {grade.key or 'Chưa thể giải'}")
            st.text(grade.explanation or grade.reason)
    for note in solution.notes:
        st.text(f"Trang {note.pages}\n{note.text}")


def practice_request(request, turns):
    """Only copy the exercise from the active turn, without its answer."""
    if not turns or not re.search(r"(câu|bài) tương tự", request, re.I):
        return request
    last = getattr(turns[-1], "solution", None)
    if not last:
        return request
    ids = requested_ids(request) or requested_ids(last.request)
    if not ids and len(last.grades) == 1:
        ids = {last.grades[0].question.question_id}
    matches = [q for q in last.sheet.questions if q.question_id in ids]
    if len(matches) != 1:
        return request
    return "Tạo một bài tự luyện mới tương tự, giữ kín đáp án. Đề mẫu:\n" + exercise_text(matches[0])


def follow_up(request, turns, retriever, prior=None):
    """Resolve a numbered or contextual question only in the active conversation."""
    if prior:
        return process(prior.sheet, request, retriever, prior=prior, previous=prior.previous)
    last = next((t.solution for t in reversed(turns) if getattr(t, "solution", None)), None)
    if not last:
        return None
    action = intent(request)
    targets = requested_ids(request)
    if not action or action == "grade" or "bài tự luyện" in request.lower() or "tương tự" in request.lower():
        return None
    if not targets and action == "translate" and re.search(r"dịch câu (đó|này|trên)", request, re.I):
        if not getattr(turns[-1], "solution", None):
            return None
        if len(last.grades) != 1:
            return Solution(last.sheet, request, issues=["Bạn muốn dịch câu số mấy?"])
        request = f"Dịch câu {last.grades[0].question.question_id} sang tiếng Việt"
        targets = requested_ids(request)
    if not targets and action == "solve":
        if not re.search(r"vì sao|tại sao|phương án|đáp án|giải thích|why|câu này|trong đề|toàn bộ đề", request, re.I):
            return None
        if not re.search(r"hết|toàn bộ", request, re.I):
            if not getattr(turns[-1], "solution", None):
                return None
            if len(last.grades) != 1:
                if re.search(r"phương án|đáp án|câu này", request, re.I):
                    return Solution(last.sheet, request, issues=["Bạn muốn hỏi về câu số mấy trong đề?"])
                return None
            request = f"Câu {last.grades[0].question.question_id}. {request}"
            targets = requested_ids(request)
    known = [f"{g.question.question_id}={g.key}" for g in last.grades
             if g.key and g.question.question_id in targets]
    previous = "\nĐáp án lượt trước cần đối chiếu: " + ", ".join(known) if known else ""
    return process(last.sheet, request, retriever, previous=previous)


def render_grades(grades, turn_key, grading, prefill):
    if grading:
        st.write(summary(grades))
        st.caption(score_line(grades))
        weak = Counter(g.category for g in grades if g.state == "Sai" and g.category)
        if weak:
            st.caption("Cần ôn · " + " · ".join(f"{name} ({n} câu)" for name, n in weak.most_common()))
    for number, result in enumerate(grades, 1):
        q = result.question
        with st.container(border=True):
            title = f"Câu {q.question_id} · Trang {q.page_number}"
            if q.end_page != q.page_number:
                title += f"–{q.end_page}"
            if q.passage_by_page:
                title += " · Đoạn đọc trang " + ", ".join(map(str, q.passage_by_page))
            if grading:
                title += f" · {result.state}"
            st.markdown(f"**{title}**")
            with st.expander("Xem câu và lựa chọn"):
                st.text(exercise_text(q))
            if grading:
                st.write(f"Bạn chọn {q.student_answer}")
            if result.key and not missing_context(q):
                st.text(f"{result.origin} · {result.key}. {q.options[result.key]}")
            if result.reason:
                st.warning(result.reason if grading else f"Chưa thể giải. {result.reason}")
            if result.explanation:
                st.text(result.explanation)
                if result.distractors:
                    st.text("Phương án sai · " + result.distractors)
                st.text(f"{result.category} · {result.review}")
                if result.evidence:
                    st.markdown(f"[Mở nguồn cho câu {q.question_id}](#source-{turn_key}-{number})")
                    st.text(result.quote)
            elif not result.reason:
                st.caption("Chưa có lời giải được đối chiếu với nguồn.")
            if not missing_context(q):
                context = exercise_text(q)
                if grading:
                    context += f"\nEm chọn {q.student_answer}."
                    if result.origin == "Đáp án chuẩn bạn nhập":
                        context += f" Đáp án chuẩn là {result.key}."
                left, right = st.columns(2)
                left.button("Hỏi về câu này", key=f"explain_{turn_key}_{number}", on_click=prefill,
                            args=(f"Giải thích vì sao chọn đáp án câu {q.question_id}.",))
                right.button("Luyện câu tương tự", key=f"practice_{turn_key}_{number}", on_click=prefill,
                             args=(f"Cho em một bài tự luyện tương tự, giữ kín đáp án.\n{context}",))
