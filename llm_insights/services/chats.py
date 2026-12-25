import logging
import re

from asgiref.sync import sync_to_async
from django.db import close_old_connections, transaction
from django.utils import timezone

from llm_insights.attachments import payload as attachment_payload
from llm_insights.models import LLMAttachment, LLMChat, LLMMessage
from llm_insights.session_context import SESSION_FILTERS_KEY, has_session_slot

logger = logging.getLogger(__name__)


def database_sync_to_async(func):
    def wrapped(*args, **kwargs):
        close_old_connections()
        try:
            return func(*args, **kwargs)
        finally:
            close_old_connections()

    return sync_to_async(wrapped)


def group_chats_by_recency(chats):
    """Bucket newest-first chats into the sidebar's recency groups."""
    today = timezone.localdate()
    buckets = [
        ("Today", []),
        ("Yesterday", []),
        ("Previous 7 days", []),
        ("Older", []),
    ]
    for chat in chats:
        days_diff = (today - timezone.localtime(chat.updated_at).date()).days
        if days_diff <= 0:
            buckets[0][1].append(chat)
        elif days_diff == 1:
            buckets[1][1].append(chat)
        elif days_diff <= 7:
            buckets[2][1].append(chat)
        else:
            buckets[3][1].append(chat)
    return [(label, items) for label, items in buckets if items]


def fallback_chat_title(user_prompt):
    title = re.sub(r"\s+", " ", user_prompt.strip())
    return title[:40] + "..." if len(title) > 40 else title


def build_chat_title_prompt(conversation_history):
    visible_messages = [
        msg
        for msg in conversation_history
        if msg["role"] in {"user", "assistant"} and msg["content"]
    ]
    transcript_parts = []
    for msg in visible_messages[-8:]:
        content = re.sub(r"\s+", " ", msg["content"]).strip()
        if len(content) > 1200:
            content = f"{content[:1200]}..."
        transcript_parts.append(f"{msg['role'].title()}: {content}")

    transcript = "\n".join(transcript_parts)
    return (
        "Write a concise, specific title for this Autumn AI insights chat. "
        "Use 3 to 8 words. Avoid generic labels like Session Analysis, Chat, or Summary. "
        "Return only the title, with no quotes, markdown, or trailing punctuation.\n\n"
        f"Chat transcript:\n{transcript}"
    )


def clean_generated_chat_title(raw_title):
    title = re.sub(r"^```(?:text)?|```$", "", raw_title.strip()).strip()
    title = re.sub(r"^(title\s*:\s*)", "", title, flags=re.IGNORECASE).strip()
    title = title.strip("\"'` ").split("\n")[0].strip()
    title = re.sub(r"\s+", " ", title)
    title = title.rstrip(".:;,- ")
    if len(title) > 80:
        title = title[:77].rstrip() + "..."
    return title


async def generate_and_save_chat_title(chat_id, llm_handler, conversation_history):
    """Name the chat from its conversation, or leave its title when that fails."""
    try:
        raw_title = await llm_handler.generate_chat_title(
            build_chat_title_prompt(conversation_history)
        )
    except Exception as exc:
        logger.warning("Insights chat title failed: %s", type(exc).__name__)
        return

    title = clean_generated_chat_title(raw_title)
    if not title:
        return

    def save_title():
        chat = LLMChat.objects.get(id=chat_id)
        chat.title = title
        chat.save(update_fields=["title", "updated_at"])

    await database_sync_to_async(save_title)()


def load_chat_history(chat_obj, send_files):
    """The turns a handler resends to the model. Attached files in send_files
    (ids) are read back from storage; the rest are named in a note instead."""
    return [
        {
            "id": message.pk,
            "role": message.role,
            "content": message.content,
            "refusal": message.metadata.get("refusal", False),
            "attachments": [
                attachment_payload(a, send_file=a.id in send_files, earlier=True)
                for a in message.attachments.all()
            ],
        }
        for message in chat_obj.messages.prefetch_related("attachments")
    ]


class QuestionAlreadyAnswered(ValueError):
    pass


async def save_llm_messages(chat_id, messages_to_save, *, session_filters=None, answer_message_id=None):
    def create_messages():
        with transaction.atomic():
            chat = LLMChat.objects.select_for_update().get(id=chat_id)
            if answer_message_id is not None and chat.messages.last().pk != answer_message_id:
                raise QuestionAlreadyAnswered("This question already has a reply. Refresh the chat.")
            for msg in messages_to_save:
                if answer_message_id is not None and msg["role"] == "user":
                    # The provider needed the question as its new input. Its
                    # original row and attached files are already in the chat.
                    continue
                metadata = {
                    "sources": msg.get("sources", []),
                    "model": msg.get("model", ""),
                    "usage": msg.get("usage", {}),
                    "auth_source": msg.get("auth_source", ""),
                    "error": msg.get("error", False),
                    "error_message": msg.get("error_message", ""),
                    "refusal": msg.get("refusal", False),
                }
                if (
                    msg["role"] == "system"
                    and has_session_slot(msg["content"])
                    and session_filters is not None
                ):
                    metadata[SESSION_FILTERS_KEY] = session_filters
                created = LLMMessage.objects.create(
                    chat=chat,
                    role=msg["role"],
                    content=msg["content"],
                    metadata=metadata,
                )
                attachment_ids = [a["id"] for a in msg.get("attachments") or []]
                if attachment_ids:
                    LLMAttachment.objects.filter(
                        id__in=attachment_ids, user_id=chat.user_id, message__isnull=True
                    ).update(message=created)

    await database_sync_to_async(create_messages)()


async def save_partial_stream_messages(
    chat_id,
    previous_history,
    llm_handler,
    user_prompt,
    assistant_content,
    model,
    error_message,
    attachments=None,
    *,
    session_filters=None,
    answer_message_id=None,
):
    current_history = llm_handler.get_conversation_history() if llm_handler else []
    pending_messages = current_history[len(previous_history):]
    if not any(msg["role"] == "assistant" for msg in pending_messages):
        pending_messages += [
            {"role": "user", "content": user_prompt, "attachments": attachments},
            {
                "role": "assistant",
                "content": assistant_content,
                "model": model,
                "usage": {"prompt": 0, "response": 0},
                "error": True,
                "error_message": error_message,
            },
        ]
    await save_llm_messages(chat_id, pending_messages, session_filters=session_filters,
                            answer_message_id=answer_message_id)
