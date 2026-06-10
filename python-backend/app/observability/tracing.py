import os

from langfuse.callback import CallbackHandler


def get_trace_handler(session_id: str = "", user_id: str = "anonymous") -> CallbackHandler | None:
    if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
        return None
    return CallbackHandler(session_id=session_id or None, user_id=user_id)
