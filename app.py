"""Streamlit document assistant with a session-local conversation history."""

import re
from collections import Counter
from dataclasses import dataclass
from html import escape
from pathlib import Path
from textwrap import shorten

import streamlit as st

from llm import get_config
from rag import CITATION, NO_ANSWER, Answer, ask
from retriever import Retriever, load_directory, read_document


APP_DIR = Path(__file__).parent
SEARCH_MODE = "Tra cứu tài liệu"
AI_MODE = "Hỏi đáp AI"
DOCUMENT_TITLES = {
    "01-tu-loai.md": "Từ loại tiếng Anh",
    "02-ngu-phap.md": "Cấu trúc và ngữ pháp tiếng Anh",
    "03-tu-vung.txt": "Từ vựng TOEIC theo chủ đề",
    "04-toeic-parts.pdf": "Hướng dẫn TOEIC Part 1–7",
    "05-ngu-phap-toeic.md": "Ngữ pháp TOEIC nền tảng",
    "06-tu-vung-toeic.md": "Từ vựng TOEIC theo chủ đề công việc",
    "07-listening-toeic.md": "TOEIC Listening · Part 1–4",
    "08-reading-toeic.md": "TOEIC Reading · Part 5–7",
    "09-cac-tu-de-nham.txt": "Các từ và cấu trúc dễ nhầm trong TOEIC",
}
SUGGESTIONS = (
    ("Phân biệt hard và hardly như thế nào?", ":material/translate:"),
    ("Khi nào sử dụng thì hiện tại hoàn thành?", ":material/schedule:"),
    ("Làm sao nhận biết vị trí cần điền tính từ?", ":material/edit_note:"),
    ("Cách làm câu hỏi WHY trong TOEIC Part 2?", ":material/headphones:"),
    ("Phân biệt because và because of?", ":material/compare_arrows:"),
)
FOLLOW_UPS = (
    (("why", "part 2"), (
        "Câu hỏi WHY trong TOEIC Part 2 có nhất thiết trả lời bằng because không?",
        "Trong Part 2, khi nào Why don't you là lời đề xuất?",
    )),
    (("hard", "hardly"), (
        "They worked hard và They hardly worked khác nghĩa thế nào?",
        "Hard có thể làm tính từ trong cụm a hard task không?",
    )),
    (("hiện tại hoàn thành",), (
        "Since và for khác nhau thế nào khi nói về thời gian?",
        "Vì sao không dùng hiện tại hoàn thành với yesterday?",
    )),
    (("tính từ",), (
        "Vì sao nói The instructions seem clear thay vì seem clearly?",
        "Careful và carefully khác nhau thế nào trong câu?",
    )),
    (("because", "because of"), (
        "Điền because hay because of trước a power outage?",
        "Due to đi với cụm danh từ hay một mệnh đề đầy đủ?",
    )),
)


@dataclass
class Turn:
    question: str
    answer: Answer
    error: str = ""
    mode: str = AI_MODE


def new_conversation():
    conversations = st.session_state.conversations
    conversation_id = max(conversations)
    if conversations[conversation_id]:
        conversation_id += 1
        conversations[conversation_id] = []
    st.session_state.active_conversation = conversation_id
    st.session_state.question = ""


def select_conversation(conversation_id):
    st.session_state.active_conversation = conversation_id
    st.session_state.question = ""


def prefill_question(question):
    st.session_state.question = question


def document_chunks(uploaded_files):
    chunks = load_directory(APP_DIR / "data")
    filenames = {chunk.filename.casefold() for chunk in chunks}

    # Reuse parsed uploads across reruns, keeping only files attached to this session.
    previous = st.session_state.get("parsed_uploads", {})
    current = {}
    for file in uploaded_files:
        name = file.name.casefold()
        if name in filenames:
            st.warning(f"Tên tệp {file.name} đã có trong kho. Hãy đổi tên rồi tải lại.")
            continue

        try:
            if file.file_id in previous:
                parsed = previous[file.file_id]
            else:
                parsed = read_document(file.name, file.getvalue())
        except Exception:
            st.warning(f"Không đọc được tệp {file.name}. Hãy chọn tệp có văn bản hợp lệ.")
            continue

        current[file.file_id] = parsed
        chunks.extend(parsed)
        filenames.add(name)

    st.session_state.parsed_uploads = current
    return chunks


def sidebar():
    with st.sidebar:
        st.html("""
            <div class="desk-brand">
                <span class="desk-mark" aria-hidden="true">T</span>
                <strong>TOEIC Tutor AI</strong>
            </div>
        """)
        with st.container(key="new_conversation"):
            st.button("Cuộc hội thoại mới", icon=":material/add:", on_click=new_conversation)

        conversations = st.session_state.conversations
        titles = {
            chat_id: shorten(turns[0].question, width=64, placeholder="…") if turns else "Hội thoại mới"
            for chat_id, turns in conversations.items()
        }
        repeated_titles = Counter(titles.values())
        active_id = st.session_state.active_conversation
        st.markdown("**Lịch sử hội thoại**")
        with st.container(key="conversation_history"):
            for chat_id in reversed(conversations):
                title = titles[chat_id]
                if repeated_titles[title] > 1:
                    title = f"#{chat_id} · {title}"
                label = re.sub(r"([\\[\]_*~:])", r"\\\1", title)
                state = "active" if chat_id == active_id else "item"
                st.button(label, key=f"history_{state}_{chat_id}", on_click=select_conversation, args=(chat_id,))
        mode = st.radio("Chế độ", [AI_MODE, SEARCH_MODE], key="mode")
        if mode == AI_MODE:
            st.caption("Giải thích bằng tiếng Việt và dẫn nguồn hỗ trợ.")
        else:
            st.caption("Hiển thị tên mục và đoạn gốc để đọc trực tiếp.")
        with st.expander("Thêm tài liệu"):
            uploaded = st.file_uploader(
                "PDF, TXT hoặc Markdown",
                type=["pdf", "txt", "md"],
                accept_multiple_files=True,
            )
            chunks = document_chunks(uploaded)

    return mode, Retriever(chunks)


def api_error_message(error: Exception) -> str:
    detail = str(error)
    status = re.match(r"HTTP ([1-5][0-9]{2})\b", detail)
    if status:
        code = int(status[1])
        if code in (401, 403):
            return f"Dịch vụ AI từ chối quyền truy cập (HTTP {code}). Hãy kiểm tra cấu hình kết nối."
        if code == 402:
            return "Tài khoản API cần được kiểm tra số dư hoặc trạng thái thanh toán (HTTP 402)."
        if code == 429:
            return "Dịch vụ AI đang giới hạn lượt gọi (HTTP 429). Hãy thử lại sau."
        return f"Dịch vụ AI chưa thể trả lời (HTTP {code}). Hãy thử lại sau."
    if detail.startswith("Hết thời gian chờ"):
        return "Dịch vụ AI phản hồi quá lâu. Hãy thử lại sau."
    if isinstance(error, ValueError):
        return "Dịch vụ AI chưa được cấu hình đầy đủ. Hãy kiểm tra cấu hình kết nối."
    return "Chưa nhận được câu trả lời từ dịch vụ AI. Hãy thử lại sau."


def answer_question(question: str, retriever: Retriever, mode: str) -> Turn:
    if mode == SEARCH_MODE:
        hits = retriever.search(question)
        text = f"Tìm thấy {len(hits)} đoạn tài liệu liên quan." if hits else NO_ANSWER
        return Turn(question, Answer(text, hits, [], False), mode=mode)

    try:
        return Turn(question, ask(question, retriever, get_config()))
    except (ValueError, RuntimeError) as error:
        hits = retriever.search(question)
        return Turn(question, Answer("", hits, [], False), api_error_message(error))


def citation_link(turn_key, number):
    return fr"[\[S{number}\]](#source-{turn_key}-{number})"


def link_citations(text, cited_ids, turn_key):
    def link_group(match):
        links = []
        for label in match[1].split(","):
            number = int(label.strip()[1:])
            if number in cited_ids:
                links.append(citation_link(turn_key, number))
        return " ".join(links) or match[0]

    return CITATION.sub(link_group, text)


def source_numbers(answer):
    return answer.cited_ids or range(1, len(answer.hits) + 1)


def render_source(chunk, turn_key, number, cited):
    excerpt = getattr(chunk, "excerpt", None) or chunk.text
    section = getattr(chunk, "heading", None)
    readable_filename = re.sub(r"[\s_-]+", " ", Path(chunk.filename).stem).strip()
    title = DOCUMENT_TITLES.get(chunk.filename, readable_filename or "Tài liệu bổ sung")
    first_line, _, rest = excerpt.partition("\n")
    first_line_title = re.sub(r"^(?:#{1,6}|\[\d+\])[ \t]+", "", first_line).strip().rstrip("#").rstrip()
    body = rest.lstrip("\n") if first_line_title == section and rest.strip() else excerpt
    anchor = f"source-{turn_key}-{number}"
    label = f"S{number}" if cited else f"S{number} · Đoạn liên quan"
    section_markup = f'<p class="desk-source-section">{escape(section)}</p>' if section else ""
    page_markup = f'<p class="desk-source-page">Trang {chunk.page}</p>' if chunk.page is not None else ""
    with st.container(key=f"source_entry_{turn_key}-{number}"):
        st.html(f"""
            <div id="{anchor}" class="desk-source-info">
                <span class="desk-source-number">{label}</span>
                <h3>{escape(title)}</h3>
                {section_markup}
                {page_markup}
                <details class="desk-source-details">
                    <summary>Chi tiết nguồn</summary>
                    <p>Tệp gốc <code>{escape(chunk.filename)}</code></p>
                </details>
            </div>
        """)
        if Path(chunk.filename).suffix.lower() == ".md":
            st.markdown(body)
        else:
            st.text(body)


def render_source_panel(turns, conversation_id):
    with st.container(key="source_panel"):
        st.html("""
            <header class="desk-source-panel-heading">
                <h2>Nguồn trích dẫn</h2>
                <a href="#sources-closed" class="desk-source-close">Đóng</a>
            </header>
            <p class="desk-source-empty">Chọn một nhãn nguồn trong hội thoại để đọc đoạn gốc.</p>
        """)
        for index, turn in enumerate(turns):
            answer = turn.answer
            for number in source_numbers(answer):
                render_source(answer.hits[number - 1].chunk, f"{conversation_id}-{index}",
                              number, number in answer.cited_ids)


def follow_up_questions(turn):
    if turn.error or turn.answer.text == NO_ANSWER or not turn.answer.hits:
        return ()
    question = turn.question.casefold()
    for phrases, suggestions in FOLLOW_UPS:
        if all(phrase in question for phrase in phrases):
            return suggestions
    return ()


def render_follow_ups(turn, turn_key):
    suggestions = follow_up_questions(turn)
    if suggestions:
        with st.container(key=f"follow_ups_{turn_key}"):
            st.caption("Hỏi tiếp")
            for index, question in enumerate(suggestions):
                st.button(question, key=f"follow_{turn_key}_{index}", on_click=prefill_question, args=(question,))


def render_answer(turn, turn_key, mode):
    answer = turn.answer
    label = "Tra cứu tài liệu" if mode == SEARCH_MODE else "TOEIC Tutor AI"
    st.html(f'<p class="desk-message-label">{label}</p>')
    if turn.error:
        st.warning(turn.error)
        st.caption("Bạn có thể chuyển sang Tra cứu tài liệu để tiếp tục.")
    elif answer.text == NO_ANSWER:
        st.write(NO_ANSWER)
        st.caption("Hãy gửi nguyên câu hỏi và các lựa chọn. Với bài nghe hoặc đọc, bổ sung lời thoại hoặc đoạn văn liên quan.")
    elif answer.used_model:
        with st.container(key=f"answer_{turn_key}"):
            st.markdown(link_citations(answer.text, answer.cited_ids, turn_key))
    else:
        st.write(answer.text)
        st.caption("Chọn một nguồn để đọc đoạn gốc.")

    if answer.hits and not answer.cited_ids:
        with st.container(key=f"answer_sources_{turn_key}"):
            st.markdown(" ".join(citation_link(turn_key, number) for number in source_numbers(answer)))

    if mode == AI_MODE:
        render_follow_ups(turn, turn_key)


def render_turn_result(turn, turn_key):
    mode = getattr(turn, "mode", SEARCH_MODE if turn.answer.text.startswith("Tìm thấy") else AI_MODE)
    with st.chat_message("assistant", avatar=":material/school:"):
        render_answer(turn, turn_key, mode)
    if mode == SEARCH_MODE:
        render_follow_ups(turn, turn_key)


def render_question(question):
    with st.chat_message("user"):
        st.text(question)


st.set_page_config(page_title="TOEIC Tutor AI", page_icon=":material/school:", layout="wide")
st.html(APP_DIR / "styles.css")

if "conversations" not in st.session_state:
    st.session_state.conversations = {1: []}
    st.session_state.active_conversation = 1

mode, retriever = sidebar()
conversation_id = st.session_state.active_conversation
turns = st.session_state.conversations[conversation_id]

placeholder = "Tìm trong tài liệu học tập…" if mode == SEARCH_MODE else "Hỏi về tiếng Anh hoặc TOEIC…"
question = (st.chat_input(placeholder, key="question") or "").strip()
with st.container(key="conversation"):
    if turns or question:
        st.html('<header class="desk-session"><h1>TOEIC Tutor AI</h1></header>')
    else:
        st.html("""
            <header class="desk-intro">
                <h1>TOEIC Tutor AI</h1>
                <p>Chào bạn! Cùng học ngữ pháp, từ vựng và cách làm bài TOEIC bằng ví dụ có nguồn.</p>
            </header>
        """)
        with st.container(key="suggestions"):
            st.markdown("**Câu hỏi gợi ý**")
            for row in (SUGGESTIONS[:3], SUGGESTIONS[3:]):
                for column, (suggestion, icon) in zip(st.columns(len(row)), row):
                    with column:
                        st.button(suggestion, icon=icon, on_click=prefill_question, args=(suggestion,))

    for index, turn in enumerate(turns):
        render_question(turn.question)
        render_turn_result(turn, f"{conversation_id}-{index}")

    if question:
        render_question(question)
        status = "Đang tìm trong tài liệu…" if mode == SEARCH_MODE else "Đang tìm tài liệu và chờ dịch vụ AI…"
        with st.spinner(status):
            turn = answer_question(question, retriever, mode)
            turns.append(turn)
        render_turn_result(turn, f"{conversation_id}-{len(turns) - 1}")

# The source panel is a page-level sibling of the entire conversation.
render_source_panel(turns, conversation_id)

# Refresh the history selector after the first question gives this chat its title.
if question and len(turns) == 1:
    st.rerun()
