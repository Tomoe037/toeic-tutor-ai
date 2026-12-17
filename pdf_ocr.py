"""One offline OCR process per PDF. MuPDF and Tesseract stay outside Streamlit threads."""

import json
import os
from pathlib import Path
import subprocess
import sys
from contextlib import ExitStack, contextmanager, suppress
from threading import BoundedSemaphore, Timer


OCR_SLOT = BoundedSemaphore(1)


class OcrError(ValueError):
    pass


@contextmanager
def open_ocr(content, *, layout=False):
    if not OCR_SLOT.acquire(timeout=10):
        raise OcrError("OCR đang bận. Hãy thử lại sau khi tài liệu khác xử lý xong.")
    try:
        with _worker(content, layout) as recognize:
            yield recognize
    finally:
        OCR_SLOT.release()


@contextmanager
def _worker(content, layout):
    command = [sys.executable, "-u", str(Path(__file__).resolve()), str(len(content))]
    if layout:
        command.append("--layout")
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          env={**os.environ, "OMP_THREAD_LIMIT": "1"}) as process:
        try:
            process.stdin.write(content)

            def recognize(page_number):
                process.stdin.write(f"{page_number}\n".encode("ascii"))
                process.stdin.flush()
                timer = Timer(45, process.kill)
                timer.start()
                try:
                    reply = process.stdout.readline()
                finally:
                    timer.cancel()
                if not reply:
                    raise OcrError("Tiến trình OCR đã dừng. Hãy thử chia PDF thành các phần nhỏ hơn.")
                result = json.loads(reply)
                if "error" in result:
                    raise OcrError(result["error"])
                return result if layout else result["text"]

            yield recognize
        except (BrokenPipeError, OSError) as exc:
            raise OcrError("Không kết nối được với OCR cục bộ. Kiểm tra môi trường Python và bộ nhớ.") from exc
        finally:
            with suppress(BrokenPipeError):
                process.stdin.close()
            if process.poll() is None:
                process.terminate()


def recognize_pages(size):
    import pymupdf

    candidates = [os.environ.get("TESSDATA_PREFIX"),
                  Path(os.environ.get("LOCALAPPDATA", Path.home())) / "TOEICTutorAI" / "tessdata",
                  "/usr/share/tesseract-ocr/5/tessdata", "/usr/share/tessdata"]
    directory = next((str(p) for p in candidates if p and (Path(p) / "eng.traineddata").is_file()), None)
    # Read the supplied bytes before reporting an error so the parent can finish writing.
    data = sys.stdin.buffer.read(size)
    if not directory:
        raise OcrError("Thiếu eng.traineddata. Cài dữ liệu tiếng Anh và đặt TESSDATA_PREFIX tới thư mục chứa tệp.")
    with ExitStack() as stack:
        doc = stack.enter_context(pymupdf.open(stream=data, filetype="pdf"))
        api = None
        if "--layout" in sys.argv:
            try:
                from tesserocr import PyTessBaseAPI
                from position_ocr import extract_layout
                api = stack.enter_context(PyTessBaseAPI(path=directory, lang="eng"))
            except (ImportError, RuntimeError, OSError):
                # Other platforms can still use the original bundled Tesseract.
                api = None
        for line in sys.stdin.buffer:
            page = doc[int(line) - 1]
            if api is not None:
                print(json.dumps(extract_layout(api, page)), flush=True)
                continue
            area = max(1, page.rect.width * page.rect.height)
            dpi = max(1, min(200, int(72 * (8_000_000 / area) ** 0.5)))
            layer = page.get_textpage_ocr(language="eng", dpi=dpi, full=True, tessdata=directory)
            result = {"text": page.get_text(textpage=layer)}
            if "--layout" in sys.argv:
                # MuPDF supplies word rectangles in page points but no calibrated confidence.
                result["words"] = [w[:5] for w in page.get_text("words", textpage=layer)]
            print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        recognize_pages(int(sys.argv[1]))
    except ImportError:
        print(json.dumps({"error": "Thiếu PyMuPDF. Chạy pip install -r requirements.txt trong môi trường của ứng dụng."}))
    except OcrError as exc:
        print(json.dumps({"error": str(exc)}))
    except Exception as exc:
        print(json.dumps({"error": f"OCR gặp lỗi {type(exc).__name__}. Hãy thử xuất lại PDF hoặc chia nhỏ tài liệu."}))
