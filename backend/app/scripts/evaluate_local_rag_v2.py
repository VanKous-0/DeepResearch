"""Run Local RAG V2 offline retrieval evaluation against a JSON/JSONL dataset."""

import argparse
import json
from pathlib import Path

from service.local_rag import LocalRAGRetriever, RetrievalEvaluator


def load_dataset(path: Path):
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    if text.startswith("["):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--user-id", required=True)
    parser.add_argument("--knowledge-base-id", required=True)
    parser.add_argument("-k", type=int, default=10)
    parser.add_argument(
        "--modes",
        nargs="+",
        choices=RetrievalEvaluator.MODES,
        default=list(RetrievalEvaluator.MODES),
    )
    args = parser.parse_args()
    metrics = RetrievalEvaluator(LocalRAGRetriever()).evaluate(
        load_dataset(args.dataset),
        user_id=args.user_id,
        knowledge_base_id=args.knowledge_base_id,
        k=args.k,
        modes=args.modes,
    )
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
