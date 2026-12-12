"""Chat export loader: one part per thread, so a question and its answers stay together."""

import json
from pathlib import Path
from typing import Any

from kb.loaders.base import LoaderError, make_document
from kb.models import Document, DocumentPart, SourceMetadata

MESSAGE_KEYS = ("message_id", "author", "timestamp", "text")


def load_chat_json(path: Path, meta: SourceMetadata) -> Document:
    """Load a `{"threads": [{"thread_id", "messages": [...]}]}` chat export."""
    content: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    threads = content.get("threads")
    if not isinstance(threads, list):
        raise LoaderError(f"{meta.file_path}: expected a 'threads' list")

    parts = []
    for thread in threads:
        thread_id = thread["thread_id"]
        messages = thread["messages"]
        for message in messages:
            if missing := [key for key in MESSAGE_KEYS if key not in message]:
                raise LoaderError(f"{meta.file_path} {thread_id}: message missing {missing}")
        ids = [message["message_id"] for message in messages]
        lines = [f"[{m['timestamp']}] {m['author']}: {m['text']}" for m in messages]
        parts.append(
            DocumentPart(
                location=f"thread {thread_id} messages {ids[0]}..{ids[-1]}",
                text="\n".join(lines),
                fields={"thread_id": thread_id, "message_ids": ",".join(ids)},
            )
        )
    return make_document(meta, path, parts)
