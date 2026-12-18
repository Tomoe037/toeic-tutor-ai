"""Streamlit document assistant with a session-local conversation history."""

import re
from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass
from html import escape
from pathlib import Path
from textwrap import shorten

import streamlit as st
import streamlit.components.v1 as components

from pdf_ocr import OcrError
from grading import Grade
from solver import Solution, intent
from worksheet_ui import AI_UNAVAILABLE, composer, follow_up, practice_request, log_ai_error, render_grades, worksheet_form
from llm import STREAM_STATUS_CANCELLED, STREAM_STATUS_INTERRUPTED, get_config, streaming_enabled
from rag import CITATION, NO_ANSWER, PAGE_REFERENCE, Answer, answer_from_hits, stream_answer_from_hits, tutor_hits, task_kind
from auth import (
    build_google_oauth_pkce_url,
    build_google_oauth_url,
    ensure_fresh_user,
    exchange_pkce_code,
    generate_pkce_pair,
    get_auth_config,
    send_password_reset,
    sign_in_with_password,
    sign_out,
    sign_up_with_password,
)
from storage import SupabaseStorage
from session_store import COOKIE_NAME, DEFAULT_SESSION_TTL_S, EncryptedSessionStore
from conversation_memory import ConversationMemory
from document_store import (
    PersonalDocumentStore,
    SourceRoute,
    filter_history_for_deleted_docs,
    retrieve_multi_document,
    route_source,
)
from exercise_session import (
    generate_chat_exercise_set,
    is_create_exercise_request,
    try_handle_exercise_chat_turn,
)
from hybrid_retriever import build_retriever
from retriever import Chunk, EmptyDocumentError, Retriever, load_directory, read_document


APP_DIR = Path(__file__).parent
SEARCH_MODE = "Tra cứu tài liệu"
AI_MODE = "Hỏi đáp AI"
MODE_LABELS = {AI_MODE: "Giải thích bằng AI", SEARCH_MODE: "Tìm trong tài liệu"}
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
    "10-nen-tang-toeic.md": "Nền tảng TOEIC",
    "11-ngu-phap-mo-rong-toeic.md": "Ngữ pháp TOEIC mở rộng",
    "12-tu-vung-va-paraphrase-cong-viec.md": "Từ vựng và diễn đạt trong công việc",
    "13-listening-part-1-4-bai-giai.md": "Bài giải Listening",
    "14-reading-part-5-7-bai-giai.md": "Bài giải Reading",
    "15-chien-thuat-toeic-nang-cao.md": "Chiến thuật TOEIC nâng cao",
    "16-mau-dong-tu.md": "Các mẫu động từ dễ nhầm",
    "17-giao-tiep.md": "Giao tiếp và lời đáp",
    "18-thoi-gian.md": "Thời gian và hạn chót",
    "19-cau-da-nghia.md": "Phân tích câu đa nghĩa",
    "20-loi-nguoi-hoc.md": "Lỗi tiếng Anh thường gặp",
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
    grades: list[Grade] | None = None
    grading: bool = False
    solution: Solution | None = None
    follow_ups: tuple[str, ...] = ()
    client_turn_id: str = ""


def worksheet_turn(question, result):
    return Turn(question, Answer("", [], [], False), AI_UNAVAILABLE if result.error else "",
                grades=result.grades, grading=result.grading, solution=result)


def _persist_turn_if_signed_in(conversation_id, turn: Turn, turn_index: int, *, is_regenerate: bool = False) -> None:
    """Persist completed/cancelled/interrupted turn to Supabase when signed in (0 calls in Guest mode)."""
    auth_cfg = get_auth_config()
    auth_user = st.session_state.get("auth_user")
    if not (auth_cfg.is_configured and auth_user):
        return
    fresh_user, err_ref = ensure_fresh_user(auth_cfg, auth_user)
    if not fresh_user:
        st.session_state.pop("auth_user", None)
        if err_ref:
            st.warning(err_ref)
        return
    st.session_state["auth_user"] = fresh_user
    sb = SupabaseStorage(auth_cfg, fresh_user)
    cloud_ids = st.session_state.setdefault("cloud_conv_ids", {})
    cloud_cid = cloud_ids.get(conversation_id)
    if not cloud_cid:
        conv, err_c = sb.create_conversation(title=shorten(turn.question, width=64, placeholder="…"))
        if not conv:
            st.warning(err_c)
            return
        cloud_cid = conv.id
        cloud_ids[conversation_id] = cloud_cid

    if not turn.client_turn_id:
        import uuid
        turn.client_turn_id = f"turn-{uuid.uuid4().hex[:12]}"

    ans_text = turn.answer.text if turn.answer is not None else (turn.error or "")
    status = "error" if turn.error else (
        "cancelled" if "*Đã dừng tạo câu trả lời.*" in ans_text else (
            "interrupted" if "*Kết nối bị gián đoạn" in ans_text else "completed"
        )
    )
    cites = [
        {"filename": h.chunk.filename, "page": h.chunk.page, "heading": h.chunk.heading}
        for h in (getattr(turn.answer, "hits", None) or ())
    ]
    if is_regenerate:
        ok, err_w = sb.replace_assistant_message(
            cloud_cid, turn.client_turn_id, ans_text, status=status, seq_num=turn_index * 2 + 1, citations_meta=cites
        )
    else:
        ok, err_w = sb.save_turn(
            cloud_cid, turn.client_turn_id, turn.question, ans_text, status=status, seq_base=turn_index * 2, citations_meta=cites
        )
    if not ok and err_w:
        st.warning(err_w)


def _sync_cloud_conversations_if_needed(auth_cfg, auth_user) -> None:
    """Hydrate signed-in user's conversations from Supabase once per login (never mixes Guest data)."""
    if not (auth_cfg.is_configured and auth_user):
        return
    if st.session_state.get("cloud_loaded_uid") == auth_user.user_id:
        return
    sb = SupabaseStorage(auth_cfg, auth_user)
    convs, err = sb.list_conversations()
    if err:
        st.warning(err)
        return
    new_convs: dict[int, list[Turn]] = {}
    cloud_ids: dict[int, str] = {}
    for idx, c in enumerate(convs, start=1):
        msgs, _ = sb.load_messages(c.id)
        turns_list: list[Turn] = []
        i = 0
        while i < len(msgs):
            if msgs[i].role == "user":
                q_txt = msgs[i].content
                a_txt = msgs[i + 1].content if (i + 1 < len(msgs) and msgs[i + 1].role == "assistant") else ""
                cid_t = msgs[i].client_turn_id
                turns_list.append(Turn(q_txt, Answer(a_txt, [], [], True), client_turn_id=cid_t))
                i += 2 if (i + 1 < len(msgs) and msgs[i + 1].role == "assistant") else 1
            else:
                i += 1
        new_convs[idx] = turns_list
        cloud_ids[idx] = c.id
    if not new_convs:
        new_convs = {1: []}
    st.session_state.conversations = new_convs
    st.session_state.active_conversation = 1
    st.session_state.cloud_conv_ids = cloud_ids
    st.session_state.cloud_loaded_uid = auth_user.user_id


def _read_session_cookie() -> str:
    try:
        return str(st.context.cookies.get(COOKIE_NAME) or "").strip()
    except Exception:
        return ""


def _emit_pending_cookie_js() -> None:
    op = st.session_state.pop("pending_cookie_op", None)
    if not op:
        return
    action, sid = op
    if action == "set" and sid:
        js = (
            f"<script>(function(){{var sec=window.parent.location.protocol==='https:'?'; Secure':'';"
            f"window.parent.document.cookie='{COOKIE_NAME}={sid}; Path=/; Max-Age={DEFAULT_SESSION_TTL_S}; SameSite=Lax'+sec;}})();</script>"
        )
    else:
        js = (
            f"<script>(function(){{"
            f"window.parent.document.cookie='{COOKIE_NAME}=; Path=/; Max-Age=0; SameSite=Lax';}})();</script>"
        )
    components.html(js, height=0)


def _handle_oauth_callback(auth_cfg) -> None:
    """Process Google OAuth PKCE callback (?code=...&oauth_state=...) and immediately clean URL."""
    if not auth_cfg.is_configured:
        return
    qp = st.query_params
    err_param = qp.get("error") or qp.get("error_description")
    code = qp.get("code")
    if not err_param and not code:
        return

    oauth_state = str(qp.get("oauth_state") or "").strip()
    st.query_params.clear()

    if err_param:
        st.session_state["oauth_notice"] = "Bạn đã hủy đăng nhập Google hoặc phiên OAuth không hợp lệ."
        st.rerun()
        return

    store = EncryptedSessionStore()
    verifier = store.consume_oauth_verifier(oauth_state)
    if not verifier:
        st.session_state["oauth_notice"] = "Phiên đăng nhập Google đã hết hạn hoặc không hợp lệ. Vui lòng thử lại."
        st.rerun()
        return

    user, err = exchange_pkce_code(auth_cfg, str(code), verifier)
    if user:
        new_sid = store.create_session(user)
        for _k in (
            "cloud_loaded_uid", "cloud_conv_ids",
            "personal_document_store", "conversation_memories",
            "active_exercises", "exercise_histories",
        ):
            st.session_state.pop(_k, None)
        st.session_state["auth_user"] = user
        st.session_state["auth_session_id"] = new_sid
        st.session_state["pending_cookie_op"] = ("set", new_sid)
    else:
        st.session_state["oauth_notice"] = err or "Đăng nhập Google thất bại."
    st.rerun()


def _restore_or_refresh_auth(auth_cfg) -> None:
    """Restore persistent login from opaque cookie + encrypted server store on F5/reload."""
    if not auth_cfg.is_configured:
        return
    store = EncryptedSessionStore()
    auth_user = st.session_state.get("auth_user")
    sid = st.session_state.get("auth_session_id") or _read_session_cookie()

    if auth_user is None and sid:
        restored = store.load_session(sid)
        if restored is not None:
            st.session_state["auth_user"] = restored
            st.session_state["auth_session_id"] = sid
            auth_user = restored
        else:
            st.session_state["pending_cookie_op"] = ("clear", "")

    if auth_user is not None:
        fresh_user, err_ref = ensure_fresh_user(auth_cfg, auth_user)
        if fresh_user is not None:
            st.session_state["auth_user"] = fresh_user
            if sid and fresh_user.access_token != auth_user.access_token:
                store.save_session(sid, fresh_user)
            _sync_cloud_conversations_if_needed(auth_cfg, fresh_user)
        elif err_ref and "kết nối" in err_ref.casefold():
            # Transient network error: do NOT delete valid session
            st.warning(err_ref)
        else:
            if sid:
                store.revoke_session(sid)
            st.session_state["pending_cookie_op"] = ("clear", "")
            st.session_state.pop("auth_user", None)
            st.session_state.pop("auth_session_id", None)
            st.session_state.pop("cloud_loaded_uid", None)
            if err_ref:
                st.warning(err_ref)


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


@dataclass(frozen=True)
class ParsedUpload:
    chunks: list[Chunk]
    error: str = ""


def parse_upload(file, limit_mb, on_progress):
    if file.size > limit_mb * 1024 * 1024:
        return ParsedUpload([], f"Tệp vượt giới hạn {limit_mb} MB. Hãy chia nhỏ rồi tải lại.")
    try:
        return ParsedUpload(read_document(file.name, file.getvalue(), on_progress=on_progress))
    except OcrError as exc:
        return ParsedUpload([], str(exc))
    except EmptyDocumentError:
        if Path(file.name).suffix.lower() == ".pdf":
            return ParsedUpload([], "PDF không có lớp văn bản đọc được. Không nhận diện được chữ. Hãy kiểm tra trang trắng, độ nét và chiều xoay của bản scan.")
        return ParsedUpload([], "Tệp không có nội dung văn bản.")
    except UnicodeDecodeError:
        return ParsedUpload([], "Hãy lưu tệp dưới dạng UTF-8 rồi tải lại.")
    except Exception:
        return ParsedUpload([], "Tệp có thể bị hỏng hoặc bị khóa. Hãy mở thử trên máy hoặc xuất lại tệp.")


def document_index(uploaded_files, limit_mb):
    state = st.session_state
    directory = APP_DIR / "data"
    files = []
    for path in sorted(directory.iterdir()):
        if path.is_file() and path.suffix.lower() in {".pdf", ".md", ".txt"}:
            info = path.stat()
            files.append((path.name, info.st_size, info.st_mtime_ns))
    revision = tuple(files)
    changed = state.get("document_revision") != revision or "default_document_chunks" not in state
    if changed:
        defaults = load_directory(directory)
    else:
        defaults = state.default_document_chunks
    filenames = {chunk.filename.casefold() for chunk in defaults}

    previous = state.get("parsed_uploads_ocr", {})
    indexed_ids = state.get("indexed_upload_ids_ocr", ())
    current = {}
    indexed = {}
    statuses = {}

    for file in uploaded_files:
        status = st.empty()
        name = re.sub(r"([\\`*_\[\]<>])", r"\\\1", file.name)
        normalized = file.name.casefold()
        if normalized in filenames:
            status.warning(f"Tên tệp {name} đã có trong kho. Hãy đổi tên rồi tải lại.")
            continue

        parsed = previous.get(file.file_id)
        if parsed is None:
            status.info(f"Đang đọc tệp {name}…")
            def show_page(number, total, phase):
                status.progress((number - 1) / total, text=f"{phase} {name} · trang {number}/{total}")

            parsed = parse_upload(file, limit_mb, show_page)
        current[file.file_id] = parsed
        if parsed.error:
            status.warning(f"Không đọc được tệp {name}. {parsed.error}")
            continue

        filenames.add(normalized)
        indexed[file.file_id] = parsed.chunks
        statuses[file.file_id] = (status, name)
        if file.file_id not in indexed_ids:
            status.info(f"Đang cập nhật chỉ mục cho tệp {name}…")

    if changed or "document_retriever" not in state or tuple(indexed) != indexed_ids:
        chunks = defaults + [chunk for passages in indexed.values() for chunk in passages]
        state.document_retriever = build_retriever(chunks, lexical=Retriever(chunks))
        state.default_document_chunks = defaults
        state.document_revision = revision
        state.indexed_upload_ids_ocr = tuple(indexed)
    state.parsed_uploads_ocr = current

    for file_id, (status, name) in statuses.items():
        status.success(f"Sẵn sàng tra cứu · {name} ({len(indexed[file_id])} đoạn)")
    return state.document_retriever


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

        auth_cfg = get_auth_config()
        _handle_oauth_callback(auth_cfg)
        _restore_or_refresh_auth(auth_cfg)
        _emit_pending_cookie_js()
        auth_user = st.session_state.get("auth_user")
        oauth_notice = st.session_state.pop("oauth_notice", None)
        if oauth_notice:
            st.warning(oauth_notice)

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
        mode = st.radio("Chế độ", [AI_MODE, SEARCH_MODE], format_func=MODE_LABELS.__getitem__, key="mode")
        if mode == AI_MODE:
            st.caption("Giải thích bằng tiếng Việt và dẫn nguồn hỗ trợ.")
        else:
            st.caption("Hiển thị tên mục và đoạn gốc để đọc trực tiếp.")
        with st.expander("Thêm tài liệu"):
            limit_mb = st.get_option("server.maxUploadSize")
            st.caption(
                f"Tối đa {limit_mb} MB mỗi tệp. Khi đang tải lên, vòng quay cạnh tên tệp "
                "cho biết trình duyệt đang gửi dữ liệu. Chờ thông báo sẵn sàng trước khi tra cứu."
            )
            uploaded = st.file_uploader(
                "PDF, TXT hoặc Markdown",
                type=["pdf", "txt", "md"],
                accept_multiple_files=True,
            )
            index = document_index(uploaded, limit_mb)
        if auth_cfg.is_configured:
            with st.expander("Tài khoản" if not auth_user else f"👤 {auth_user.display_name}", expanded=False):
                if auth_user:
                    st.caption(auth_user.email)
                    cloud_cid = st.session_state.get("cloud_conv_ids", {}).get(st.session_state.active_conversation)
                    if cloud_cid:
                        new_t = st.text_input("Đổi tên hội thoại", key="rename_conv_input")
                        c_ren, c_del = st.columns(2)
                        with c_ren:
                            if st.button("Lưu tên", key="btn_rename_conv") and new_t.strip():
                                ok, err_r = SupabaseStorage(auth_cfg, auth_user).rename_conversation(cloud_cid, new_t)
                                if ok:
                                    st.success("Đã đổi tên.")
                                else:
                                    st.warning(err_r)
                        with c_del:
                            if st.button("Xóa hội thoại", key="btn_del_conv"):
                                ok, err_d = SupabaseStorage(auth_cfg, auth_user).delete_conversation(cloud_cid)
                                if ok:
                                    st.session_state.pop("cloud_loaded_uid", None)
                                    st.rerun()
                                else:
                                    st.warning(err_d)
                    if st.button("Đăng xuất", key="btn_sign_out", type="secondary"):
                        sign_out(auth_cfg, auth_user.access_token)
                        sid = st.session_state.pop("auth_session_id", None) or _read_session_cookie()
                        if sid:
                            EncryptedSessionStore().revoke_session(sid)
                        st.session_state["pending_cookie_op"] = ("clear", "")
                        for _k in (
                            "auth_user", "cloud_loaded_uid", "cloud_conv_ids",
                            "personal_document_store", "conversation_memories",
                            "active_exercises", "exercise_histories",
                        ):
                            st.session_state.pop(_k, None)
                        st.session_state.conversations = {1: []}
                        st.session_state.active_conversation = 1
                        st.rerun()
                else:
                    if "google_oauth_url" not in st.session_state:
                        import secrets as _sec
                        _st_tok = _sec.token_urlsafe(16)
                        _ver, _chal = generate_pkce_pair()
                        EncryptedSessionStore().store_oauth_verifier(_st_tok, _ver)
                        st.session_state["google_oauth_url"] = build_google_oauth_pkce_url(
                            auth_cfg, oauth_state=_st_tok, code_challenge=_chal
                        )
                    google_url = st.session_state.get("google_oauth_url", "")
                    if google_url:
                        st.link_button("Đăng nhập với Google", google_url, use_container_width=True)
                    tab_in, tab_up, tab_fp = st.tabs(["Đăng nhập", "Đăng ký", "Quên MK"])
                    with tab_in:
                        with st.form("supabase_login_form", clear_on_submit=False):
                            em = st.text_input("Email", key="login_email")
                            pw = st.text_input("Mật khẩu", type="password", key="login_pw")
                            if st.form_submit_button("Đăng nhập"):
                                u, err = sign_in_with_password(auth_cfg, em, pw)
                                if u:
                                    new_sid = EncryptedSessionStore().create_session(u)
                                    st.session_state["auth_user"] = u
                                    st.session_state["auth_session_id"] = new_sid
                                    st.session_state["pending_cookie_op"] = ("set", new_sid)
                                    st.rerun()
                                else:
                                    st.warning(err)
                    with tab_up:
                        with st.form("supabase_signup_form", clear_on_submit=False):
                            em_up = st.text_input("Email", key="signup_email")
                            pw_up = st.text_input("Mật khẩu (>= 6 ký tự)", type="password", key="signup_pw")
                            if st.form_submit_button("Tạo tài khoản"):
                                u, msg = sign_up_with_password(auth_cfg, em_up, pw_up)
                                if u:
                                    new_sid = EncryptedSessionStore().create_session(u)
                                    st.session_state["auth_user"] = u
                                    st.session_state["auth_session_id"] = new_sid
                                    st.session_state["pending_cookie_op"] = ("set", new_sid)
                                    st.rerun()
                                else:
                                    st.info(msg)
                    with tab_fp:
                        with st.form("supabase_forgot_form", clear_on_submit=False):
                            em_fp = st.text_input("Email đã đăng ký", key="forgot_email")
                            if st.form_submit_button("Gửi liên kết đặt lại"):
                                ok, msg = send_password_reset(auth_cfg, em_fp)
                                (st.success if ok else st.warning)(msg)

    doc_store = st.session_state.setdefault("personal_document_store", PersonalDocumentStore())
    active_conv = st.session_state.active_conversation
    for doc in doc_store.list_documents(active_conv):
        c1, c2 = st.columns([4, 1])
        with c1:
            ver_tag = f" (v{doc.version})" if doc.version > 1 else ""
            checked = st.checkbox(
                f"{doc.sanitized_filename}{ver_tag} · {doc.chunk_count} đoạn",
                value=doc.selected_for_context,
                key=f"doc_sel_{active_conv}_{doc.document_id}",
            )
            doc_store.set_selected(active_conv, doc.document_id, checked)
        with c2:
            if st.button("Xóa", key=f"doc_del_{active_conv}_{doc.document_id}", type="tertiary"):
                removed = doc_store.remove_document(active_conv, doc.document_id)
                if removed:
                    mems = st.session_state.get("conversation_memories", {})
                    if active_conv in mems and mems[active_conv].active_document_id == removed.document_id:
                        mems[active_conv].clear_document()
                    st.rerun()
        if doc.preview_text:
            with st.expander(f"Xem trước · {doc.sanitized_filename}", expanded=False):
                st.text(doc.preview_text)
    selected_personal = doc_store.get_selected_chunks(active_conv)
    if selected_personal:
        all_chunks = list(index.chunks) + selected_personal
        index = build_retriever(all_chunks, lexical=Retriever(all_chunks))
    return mode, index


def answer_question(
    question: str,
    retriever: Retriever,
    mode: str,
    turns=(),
    *,
    on_delta=None,
    cancel_event=None,
    memory_context: str = "",
    active_topic: str = "",
    deleted_filenames: set[str] | None = None,
    override_hits: list | None = None,
) -> Turn:
    if mode == SEARCH_MODE:
        hits = retriever.search(question)
        text = f"Tìm thấy {len(hits)} đoạn tài liệu liên quan." if hits else NO_ANSWER
        return Turn(question, Answer(text, hits, [], False), mode=mode)

    history = [(turn.question, turn.answer) for turn in turns[-5:]
               if getattr(turn, "mode", AI_MODE) == AI_MODE and not turn.error
               and turn.answer is not None
               and turn.answer.text and turn.answer.text != NO_ANSWER
               and not turn.answer.text.endswith("*Đã dừng tạo câu trả lời.*")
               and not turn.answer.text.endswith("*Kết nối bị gián đoạn trước khi hoàn tất.*")
               and not getattr(turn, "solution", None) and not getattr(turn, "grades", None)]
    if deleted_filenames:
        history = filter_history_for_deleted_docs(history, deleted_filenames)
    prompt = practice_request(question, turns)
    hits = override_hits if override_hits is not None else tutor_hits(prompt, retriever, history, active_topic=active_topic)
    try:
        if on_delta is not None and streaming_enabled():
            answer, sres = stream_answer_from_hits(
                prompt, hits, get_config(), history,
                cancel_event=cancel_event, on_delta=on_delta, memory_context=memory_context,
            )
            if prompt != question and answer.text != NO_ANSWER and sres.status not in (STREAM_STATUS_CANCELLED, STREAM_STATUS_INTERRUPTED):
                answer.text = "**Bài tự luyện do AI tạo · ngoài đề gốc**\n\n" + answer.text
            err = sres.error if sres.status == STREAM_STATUS_INTERRUPTED else ""
            return Turn(question, answer, err)
        answer = answer_from_hits(prompt, hits, get_config(), history, memory_context=memory_context)
        if prompt != question and answer.text != NO_ANSWER:
            answer.text = "**Bài tự luyện do AI tạo · ngoài đề gốc**\n\n" + answer.text
        return Turn(question, answer)
    except (ValueError, RuntimeError) as error:
        log_ai_error(error)
        return Turn(question, Answer("", hits, [], False), AI_UNAVAILABLE)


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


def source_numbers(turn):
    if turn.mode == SEARCH_MODE:
        return range(1, len(turn.answer.hits) + 1)
    return turn.answer.cited_ids


def source_preview(body):
    # The sidebar shows at most three lines. Keep a short prefix at a word boundary.
    preview = "\n".join(body.splitlines()[:3])
    if len(preview) > 132:
        prefix = preview[:132]
        preview = prefix.rpartition(" ")[0] or prefix
    return f"{preview.rstrip()}…" if len(preview) < len(body) else ""


def render_source(chunk, turn_key, number, cited):
    excerpt = getattr(chunk, "excerpt", None) or chunk.text
    section = getattr(chunk, "heading", None)
    document_title = DOCUMENT_TITLES.get(chunk.filename)
    title = section or document_title or "Đoạn tài liệu"
    first_line, _, rest = excerpt.partition("\n")
    first_line_title = re.sub(r"^(?:#{1,6}|\[\d+\])[ \t]+", "", first_line).strip().rstrip("#").rstrip()
    body = rest.lstrip("\n") if first_line_title == section and rest.strip() else excerpt
    body = body.strip("\n")
    preview = source_preview(body)
    anchor = f"source-{turn_key}-{number}"
    kind = "Nguồn trích dẫn" if cited else "Đoạn liên quan"
    page_markup = f'<p class="desk-source-page">Trang {chunk.page}</p>' if chunk.page is not None else ""
    title_markup = f"<p>{escape(document_title)}</p>" if document_title and document_title != title else ""
    with st.container(key=f"source_entry_{turn_key}-{number}"):
        st.html(f"""
            <div id="{anchor}" class="desk-source-info">
                <span class="desk-source-number">S{number} · {kind}</span>
                <h3>{escape(title)}</h3>
                {page_markup}
                <details class="desk-source-details">
                    <summary>Chi tiết nguồn</summary>
                    {title_markup}
                    <p>Tệp gốc <code>{escape(chunk.filename)}</code></p>
                </details>
            </div>
        """)
        if preview:
            st.html(f'<p class="desk-source-preview">{escape(preview)}</p>')
        with st.expander("Xem đoạn gốc") if preview else nullcontext():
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
            if getattr(turn, "grades", None):
                for number, result in enumerate(turn.grades, start=1):
                    if result.evidence:
                        render_source(result.evidence.chunk, f"{conversation_id}-{index}", number, True)
                continue
            if turn.error:
                continue
            answer = turn.answer
            for number in source_numbers(turn):
                render_source(answer.hits[number - 1].chunk, f"{conversation_id}-{index}",
                              number, number in answer.cited_ids)


def follow_up_questions(turn):
    if getattr(turn, "follow_ups", None):
        return turn.follow_ups
    if turn.error or turn.answer is None or turn.answer.text == NO_ANSWER or not turn.answer.hits:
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


def render_search_results(answer, turn_key):
    for number, hit in enumerate(answer.hits, start=1):
        chunk = hit.chunk
        title = chunk.heading or "Đoạn tài liệu"
        document = DOCUMENT_TITLES.get(chunk.filename, chunk.filename)
        location = f"{document} · Trang {chunk.page}" if chunk.page is not None else document
        lines = (chunk.excerpt or chunk.text).splitlines()
        for index, line in enumerate(lines):
            heading = re.sub(r"^(?:#{1,6}|\[\d+\])\s+", "", line).strip()
            if heading == title and index + 1 < len(lines):
                lines = lines[index + 1:]
                break
        passage = " ".join(" ".join(lines).split())
        preview = source_preview(passage) or passage
        st.html(f"""
            <a class="desk-search-result" href="#source-{turn_key}-{number}">
                <strong>{escape(title)}</strong>
                <span class="desk-result-location">{escape(location)}</span>
                <span class="desk-result-preview">{escape(preview)}</span>
            </a>
        """)


def render_answer(turn, turn_key, mode):
    answer = turn.answer
    label = MODE_LABELS[SEARCH_MODE] if mode == SEARCH_MODE else "TOEIC Tutor AI"
    st.html(f'<p class="desk-message-label">{label}</p>')
    solution = getattr(turn, "solution", None)
    if solution or getattr(turn, "grades", None):
        if turn.error:
            st.warning(turn.error)
            if st.session_state.mode == AI_MODE and st.button("Thử lại", key=f"retry_{turn_key}"):
                st.session_state.retry_turn = turn_key
                st.rerun()
        if solution:
            for issue in solution.issues:
                st.caption(issue)
            for note in solution.notes:
                task = "Bản dịch" if intent(solution.request) == "translate" else "Từ vựng"
                st.text(f"{task} · {solution.sheet.filename} · Trang {note.pages}")
                st.text(note.text)
        render_grades(turn.grades, turn_key, turn.grading, prefill_question)
        return
    if turn.error:
        st.warning(turn.error)
        if st.session_state.mode == AI_MODE and st.button("Thử lại", key=f"retry_{turn_key}"):
            st.session_state.retry_turn = turn_key
            st.rerun()
        return
    elif answer.text == NO_ANSWER:
        st.write(NO_ANSWER)
        page = PAGE_REFERENCE.search(turn.question) if mode == AI_MODE else None
        if page:
            st.caption(f"Chưa đủ căn cứ để xác nhận nội dung trang {page[1]}. Hãy cung cấp trang sách cần đối chiếu.")
        elif mode == AI_MODE and task_kind(turn.question, ()) == "audio":
            st.caption("Hãy gửi lời thoại của bài nghe để mình đối chiếu.")
        elif mode == AI_MODE and task_kind(turn.question, ()) == "passage":
            st.caption("Hãy gửi đoạn văn liên quan để mình đối chiếu.")
        else:
            st.caption("Hãy gửi nguyên câu hỏi và các lựa chọn. Với bài nghe hoặc đọc, bổ sung lời thoại hoặc đoạn văn liên quan.")
    elif answer.used_model:
        with st.container(key=f"answer_{turn_key}"):
            st.markdown(link_citations(answer.text, answer.cited_ids, turn_key))
    else:
        st.write(answer.text)
        render_search_results(answer, turn_key)

    if mode == AI_MODE:
        if not turn.error and answer.text and not answer.text.endswith("*Đã dừng tạo câu trả lời.*"):
            act_cols = st.columns([1, 1, 6])
            with act_cols[0]:
                if st.button("Sao chép", key=f"copy_{turn_key}", type="tertiary", icon=":material/content_copy:"):
                    st.session_state[f"copied_{turn_key}"] = True
            with act_cols[1]:
                if not getattr(turn, "solution", None) and not getattr(turn, "grades", None):
                    if st.button("Tạo lại", key=f"regen_{turn_key}", type="tertiary", icon=":material/refresh:"):
                        st.session_state.regenerate_turn = turn_key
                        st.rerun()
            if st.session_state.pop(f"copied_{turn_key}", False):
                st.caption("Đã sao chép nội dung.")
                st.code(answer.text, language=None)
        render_follow_ups(turn, turn_key)


def render_turn_result(turn, turn_key):
    ans_text = turn.answer.text if turn.answer is not None else ""
    mode = getattr(turn, "mode", SEARCH_MODE if ans_text.startswith("Tìm thấy") else AI_MODE)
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
upload, question = composer(conversation_id, placeholder, mode == AI_MODE)
with st.container(key="conversation"):
    if turns or question or upload:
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

    retry = st.session_state.pop("retry_turn", None)
    regen = st.session_state.pop("regenerate_turn", None)
    for index, turn in enumerate(turns):
        key = f"{conversation_id}-{index}"
        render_question(turn.question)
        if key == retry and turn.error and mode == AI_MODE:
            with st.spinner("Đang thử lại…"):
                if getattr(turn, "solution", None):
                    result = follow_up(turn.solution.request, turns[:index], retriever, prior=turn.solution)
                    turn = worksheet_turn(turn.question, result)
                else:
                    turn = answer_question(turn.question, retriever, mode, turns[:index])
                turns[index] = turn
        elif key == regen and mode == AI_MODE and not getattr(turn, "solution", None):
            with st.spinner("Đang tạo lại câu trả lời…"):
                new_turn = answer_question(turn.question, retriever, mode, turns[:index])
                if not new_turn.error:
                    new_turn.client_turn_id = turn.client_turn_id
                    turn = new_turn
                    turns[index] = turn
                    _persist_turn_if_signed_in(conversation_id, turn, index, is_regenerate=True)
        render_turn_result(turn, key)

    if upload:
        exercise = worksheet_form(upload, question, conversation_id, retriever)
        if exercise:
            turns.append(worksheet_turn(f"{exercise.request} · {exercise.sheet.filename}", exercise))
            st.rerun()
    elif question:
        render_question(question)
        memories = st.session_state.setdefault("conversation_memories", {})
        conv_mem = memories.setdefault(conversation_id, ConversationMemory(conversation_id))
        turn_override = conv_mem.extract_turn_override_and_update(question)
        active_exercises = st.session_state.setdefault("active_exercises", {})
        exercise_histories = st.session_state.setdefault("exercise_histories", {})
        conv_ex_history = exercise_histories.setdefault(conversation_id, {})
        ref_info = conv_mem.resolve_reference(question)
        if ref_info.get("target") == "previous_exercise":
            prev_id = conv_mem.switch_to_previous_exercise()
            if prev_id and prev_id in conv_ex_history:
                active_exercises[conversation_id] = conv_ex_history[prev_id]
        active_ex = active_exercises.get(conversation_id)
        memory_context = conv_mem.build_compact_summary(turn_override)
        # Pin referenced exercise item into memory_context if user asks about a specific question
        if active_ex is not None and conv_mem.active_question_id:
            for _it in active_ex.items:
                if _it.number == conv_mem.active_question_id:
                    _opts = " | ".join(f"{k}. {v}" for k, v in _it.options.items())
                    _u_ans = active_ex.user_answers.get(_it.number, "chưa chọn")
                    memory_context = (
                        f"{memory_context}\n"
                        f"Câu đang hỏi trong bài tập ({active_ex.title}) — Câu {_it.number}: {_it.question} ({_opts}). "
                        f"Người học chọn: {_u_ans}."
                    ).strip()
                    break
        ex_graded = try_handle_exercise_chat_turn(question, active_ex) if mode == AI_MODE else None
        follow = follow_up(question, turns, retriever) if (mode == AI_MODE and ex_graded is None) else None
        doc_store = st.session_state.setdefault("personal_document_store", PersonalDocumentStore())
        deleted_ref = doc_store.was_deleted(conversation_id, question)
        if deleted_ref:
            msg = f"Tài liệu **{deleted_ref}** đã bị xóa khỏi hội thoại này. Bạn vui lòng tải lại nếu muốn tiếp tục tra cứu."
            turn = Turn(question, Answer(msg, [], [], False))
            turns.append(turn)
            render_turn_result(turn, f"{conversation_id}-{len(turns) - 1}")
        elif ex_graded is not None:
            md_text, grade_res = ex_graded
            conv_mem.set_exercise(
                active_ex.exercise_set_id,
                summary=f"{grade_res['correct']}/{grade_res['gradable_total']} câu khớp tham khảo AI.",
            )
            ctx_buttons = active_ex.contextual_follow_up_buttons(grade_res)
            turn = Turn(question, Answer(md_text, [], [], False), follow_ups=ctx_buttons)
            turns.append(turn)
            render_turn_result(turn, f"{conversation_id}-{len(turns) - 1}")
        elif mode == AI_MODE and is_create_exercise_request(question):
            src_ctx = ""
            if re.search(r"tài\s+liệu|chương|file|vừa\s+gửi|pdf", question, re.I):
                sel_chunks = doc_store.get_selected_chunks(conversation_id)
                if sel_chunks:
                    src_ctx = "\n\n".join(f"[{c.source_label}] {c.text[:700]}" for c in sel_chunks[:5])
            w_topics, avoid_stems = ([], [])
            if active_ex is not None and re.search(r"lỗi|vừa\s+sai|vừa\s+mắc|tương\s+tự", question, re.I):
                w_topics, avoid_stems = active_ex.wrong_topics_and_stems()
            with st.spinner("Đang tạo bộ câu hỏi luyện tập…"):
                try:
                    new_set = generate_chat_exercise_set(
                        question,
                        conversation_id,
                        get_config(),
                        source_context=src_ctx,
                        wrong_topics=w_topics,
                        avoid_stems=avoid_stems,
                    )
                except Exception as exc:
                    log_ai_error(exc)
                    new_set = None
            if new_set is not None:
                active_exercises[conversation_id] = new_set
                conv_ex_history[new_set.exercise_set_id] = new_set
                conv_mem.set_exercise(new_set.exercise_set_id)
                turn = Turn(question, Answer(new_set.visible_markdown(), [], [], True))
                turns.append(turn)
                render_turn_result(turn, f"{conversation_id}-{len(turns) - 1}")
            else:
                # Never silently fire a 2nd unvalidated LLM POST that could leak answers
                err_msg = "Chưa tạo được bộ câu hỏi đúng định dạng. Bạn hãy bấm **Tạo lại** hoặc gửi lại yêu cầu nhé."
                turn = Turn(question, None, error=err_msg)
                turns.append(turn)
                render_turn_result(turn, f"{conversation_id}-{len(turns) - 1}")
        elif follow:
            turn = worksheet_turn(question, follow)
            turns.append(turn)
            render_turn_result(turn, f"{conversation_id}-{len(turns) - 1}")
        elif mode == AI_MODE and streaming_enabled() and get_config().provider == "vilao":
            import threading
            cancel_event = threading.Event()
            st.session_state.active_stream_cancel = cancel_event
            with st.chat_message("assistant", avatar=":material/school:"):
                status_slot = st.empty()
                body_slot = st.empty()
                stop_slot = st.empty()
                status_slot.caption("Đang kết nối với AI…")
                stop_slot.button(
                    "Dừng trả lời",
                    key=f"stop_{conversation_id}_{len(turns)}",
                    type="secondary",
                    on_click=cancel_event.set,
                )

                def _on_delta(partial_text: str):
                    status_slot.caption("Đang tạo câu trả lời…")
                    body_slot.markdown(partial_text)

                turn = answer_question(
                    question, retriever, mode, turns,
                    on_delta=_on_delta, cancel_event=cancel_event,
                    memory_context=memory_context, active_topic=conv_mem.active_topic,
                )
                status_slot.empty()
                stop_slot.empty()
                body_slot.empty()
                turns.append(turn)
                _persist_turn_if_signed_in(conversation_id, turn, len(turns) - 1)
                render_answer(turn, f"{conversation_id}-{len(turns) - 1}", mode)
            st.session_state.pop("active_stream_cancel", None)
        else:
            status = "Đang tìm trong tài liệu…" if mode == SEARCH_MODE else "Đang tìm tài liệu và chờ dịch vụ AI…"
            with st.spinner(status):
                turn = answer_question(
                    question, retriever, mode, turns,
                    memory_context=memory_context, active_topic=conv_mem.active_topic,
                )
                turns.append(turn)
                _persist_turn_if_signed_in(conversation_id, turn, len(turns) - 1)
            render_turn_result(turn, f"{conversation_id}-{len(turns) - 1}")

# The source panel is a page-level sibling of the entire conversation.
render_source_panel(turns, conversation_id)

# Refresh the history selector after the first question gives this chat its title.
if question and not upload and len(turns) == 1:
    st.rerun()
