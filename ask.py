"""Run a single question in the terminal."""

import argparse
from pathlib import Path

from llm import get_config
from rag import ask
from retriever import Retriever, load_directory


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("question", help="Câu hỏi tiếng Việt hoặc tiếng Anh về ngữ pháp, từ vựng và TOEIC")
    parser.add_argument("--retrieve-only", action="store_true")
    args = parser.parse_args()

    retriever = Retriever(load_directory(Path(__file__).parent / "data"))

    try:
        if args.retrieve_only:
            hits = retriever.search(args.question)
            print("Kết quả tìm kiếm tài liệu:")
        else:
            result = ask(args.question, retriever, get_config())
            print(result.text)
            hits = result.hits

        for index, hit in enumerate(hits, start=1):
            print(f"\n[S{index}] {hit.chunk.source_label} | điểm {hit.score:.3f}")
            if args.retrieve_only:
                print(hit.chunk.text)
        if not hits and args.retrieve_only:
            print("Chưa tìm thấy thông tin trong tài liệu.")
    except (ValueError, RuntimeError) as exc:
        parser.exit(1, f"Lỗi: {exc}\n")


if __name__ == "__main__":
    main()
