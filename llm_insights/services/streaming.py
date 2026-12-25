import asyncio
import ctypes
import gc
import json
import logging
import queue
import threading

import requests
from django.db import close_old_connections
from django.http import StreamingHttpResponse
from django.utils.log import log_response

from core.templatetags.markdown_render import markdown as render_markdown
from llm_insights.llm_handlers import get_llm_handler
from llm_insights.attachments import files_to_send, payload as attachment_payload
from llm_insights.base_handler import crash_info
from llm_insights.models import LLMAttachment, LLMChat
from llm_insights.services.analysis import perform_llm_analysis_stream
from llm_insights.services.chats import (
    QuestionAlreadyAnswered,
    database_sync_to_async,
    fallback_chat_title,
    generate_and_save_chat_title,
    load_chat_history,
    save_partial_stream_messages,
)
from llm_insights.services.context import build_post_context
from llm_insights.services.handlers import (
    build_api_keys,
    get_chat_title_handler,
    provider_models,
    validate_reasoning_effort,
    validate_selection,
)

logger = logging.getLogger(__name__)

SSE_HEARTBEAT_SECONDS = 15


def stream_event(event_name, payload):
    return f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"


def stream_queue_events(event_queue, stream_done):
    while True:
        try:
            item = event_queue.get(timeout=SSE_HEARTBEAT_SECONDS)
        except queue.Empty:
            yield ": keep-alive\n\n"
            continue
        if item is stream_done:
            break
        yield item


def _error_stream(message, status):
    return StreamingHttpResponse(
        iter([stream_event("error", {"message": message})]),
        content_type="text/event-stream",
        status=status,
    )


class ContextConfirmationRequired(Exception):
    pass


def _prepare_stream_context(request, data):
    user = request.user
    selection = build_post_context(request, data)
    if selection["needs_context_confirmation"]:
        raise ContextConfirmationRequired("Select sessions in Filters before continuing this chat.")
    selected_provider, selected_model = validate_selection(
        provider_models(user), data.get("provider"), data.get("model")
    )
    selected_reasoning_effort = validate_reasoning_effort(
        selected_provider, data.get("reasoning_effort")
    )
    # Before anything is saved: refreshing a ChatGPT login can fail.
    api_keys = build_api_keys(user)
    chat_filters = {**selection["current_filters"], "reasoning_effort": selected_reasoning_effort}

    chat_obj = selection["chat_obj"]
    user_prompt = data["message"]
    new_attachments = _new_attachments(user, data.get("attachment_ids", []))
    answer_message_id = data.get("answer_message_id")
    if not chat_obj:
        chat_obj = LLMChat.objects.create(
            user=user,
            title=fallback_chat_title(user_prompt),
            model=f"{selected_provider}:{selected_model}",
            filters=chat_filters,
        )

    # The newest files first: this question's, then back through the chat.
    earlier = LLMAttachment.objects.filter(message__chat=chat_obj).order_by(
        "-message__created_at", "-created_at"
    )
    send_files = files_to_send([*new_attachments, *earlier])
    attachments = [
        attachment_payload(a, send_file=a.id in send_files) for a in new_attachments
    ]
    history = load_chat_history(chat_obj, send_files)
    if answer_message_id is not None:
        if not history or history[-1]["id"] != answer_message_id or history[-1]["role"] != "user":
            raise QuestionAlreadyAnswered("Only the final unanswered question can be answered. Refresh the chat.")
        question = history.pop()
        user_prompt = question["content"]
        attachments = question["attachments"]
    if selection["is_filtering"]:
        chat_obj.filters = chat_filters
        chat_obj.save(update_fields=["filters", "updated_at"])

    return {
        "api_keys": api_keys,
        "chat_id": chat_obj.id,
        "current_filters": selection["current_filters"],
        "history": history,
        "answer_message_id": answer_message_id,
        "attachments": attachments,
        "model": selected_model,
        "provider": selected_provider,
        "reasoning_effort": selected_reasoning_effort,
        "sessions": selection["sessions"],
        "sessions_updated": selection["is_filtering"],
        "user_prompt": user_prompt,
        "username": user.username,
    }


def _new_attachments(user, ids):
    """This question's files, in the order they were attached. Only the
    user's own, not yet sent with another question (the API view has already
    refused the request if any are missing)."""
    found = LLMAttachment.objects.filter(user=user, message__isnull=True).in_bulk(ids)
    return [found[i] for i in ids if i in found]


def release_stream_memory():
    """httpx keeps each finished request in a Response<->stream reference
    cycle, and the Request holds its whole body: the session payload plus every
    resent attachment as base64, often tens of MB per turn. Only a full
    collection frees it, and on Django's heap those are rare, so a few Insights
    turns stacked up past the instance's 512 MB and Render restarted it. Collect
    after each stream, then let glibc hand the freed pages back to the OS."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass  # Not glibc (Windows, macOS, musl).


async def _run_stream_worker(stream_context, event_queue, stream_done):
    handler = None
    title_handler = None
    streamed_chunks = []
    messages_persisted = False
    try:
        event_queue.put(stream_event("chat", {"chat_id": str(stream_context["chat_id"])}))
        handler = get_llm_handler(
            model=stream_context["model"],
            api_keys=stream_context["api_keys"],
            reasoning_effort=stream_context["reasoning_effort"],
        )
        handler.set_conversation_history(stream_context["history"])
        async for chunk in perform_llm_analysis_stream(
            llm_handler=handler,
            sessions=stream_context["sessions"],
            user_prompt=stream_context["user_prompt"],
            username=stream_context["username"],
            chat_id=stream_context["chat_id"],
            sessions_updated=stream_context["sessions_updated"],
            attachments=stream_context["attachments"],
            session_filters=stream_context["current_filters"],
            answer_message_id=stream_context["answer_message_id"],
        ):
            streamed_chunks.append(chunk)
            event_queue.put(stream_event("delta", {"content": chunk}))
        messages_persisted = True

        answer = handler.get_conversation_history()[-1]

        def finalize_stream_session():
            chat = LLMChat.objects.get(id=stream_context["chat_id"])
            chat.model = f"{stream_context['provider']}:{stream_context['model']}"
            chat.filters = {
                **(chat.filters or {}),
                "reasoning_effort": stream_context["reasoning_effort"],
            }
            chat.save()

        await database_sync_to_async(finalize_stream_session)()
        title_handler = get_chat_title_handler(handler, stream_context["api_keys"])
        await generate_and_save_chat_title(
            stream_context["chat_id"], title_handler, handler.get_conversation_history()
        )
        event_queue.put(
            stream_event(
                "done",
                {
                    "chat_id": str(stream_context["chat_id"]),
                    "content": answer["content"],
                    "html": render_markdown(answer["content"]),
                    "sources": answer.get("sources", []),
                    "usage": answer.get("usage", {}),
                    "model": stream_context["model"],
                    **({"error": True} if answer.get("error") else {}),
                },
            )
        )
    except QuestionAlreadyAnswered as exc:
        event_queue.put(stream_event("error", {"message": str(exc)}))
    except LLMChat.DoesNotExist:
        event_queue.put(stream_event("error", {"message": "This chat was deleted."}))
    except Exception as exc:
        logger.error("Insights stream crashed: %s", type(exc).__name__, exc_info=crash_info(exc))
        error_message = str(exc)
        partial_content = "".join(streamed_chunks).strip()
        assistant_content = (
            f"{partial_content}\n\nStream error: {error_message}"
            if partial_content
            else f"Stream error: {error_message}"
        )
        if not messages_persisted:
            try:
                await save_partial_stream_messages(
                    stream_context["chat_id"],
                    stream_context["history"],
                    handler,
                    stream_context["user_prompt"],
                    assistant_content,
                    stream_context["model"],
                    error_message,
                    attachments=stream_context["attachments"],
                    session_filters=stream_context["current_filters"],
                    answer_message_id=stream_context["answer_message_id"],
                )
            except Exception as save_exc:
                logger.error(
                    "Insights could not save a chat: %s",
                    type(save_exc).__name__,
                    exc_info=crash_info(save_exc),
                )
                assistant_content = (
                    f"{assistant_content}\n\nCould not save partial chat history: {save_exc}"
                )
        event_queue.put(
            stream_event(
                "done",
                {
                    "chat_id": str(stream_context["chat_id"]),
                    "content": assistant_content,
                    "html": render_markdown(assistant_content),
                    "sources": [],
                    "usage": {"prompt": 0, "response": 0},
                    "model": stream_context["model"],
                    "error": error_message,
                },
            )
        )
    finally:
        close_old_connections()
        event_queue.put(stream_done)
        # The title handler may be the same one; closing twice is harmless.
        for open_handler in (handler, title_handler):
            try:
                if open_handler:
                    await open_handler.aclose()
            except Exception:
                pass


def stream_insights_response(request, data):
    """Answer one question as server-sent events. data is the validated
    request; the caller has checked who may ask."""
    try:
        stream_context = _prepare_stream_context(request, data)
    except ContextConfirmationRequired as exc:
        return _error_stream(str(exc), 400)
    except QuestionAlreadyAnswered as exc:
        return _error_stream(str(exc), 409)
    except Exception as exc:
        response = _error_stream(str(exc), 500)
        # Refreshing a ChatGPT login is the only provider call made up to here.
        # log_response keeps Django from logging this 500 again as an error.
        provider_error = isinstance(exc, requests.RequestException)
        log_response(
            "Insights question failed: %s",
            type(exc).__name__,
            response=response,
            request=request,
            logger=logger,
            level="warning" if provider_error else "error",
            exception=None if provider_error else crash_info(exc),
        )
        return response

    event_queue = queue.Queue()
    stream_done = object()

    def run_stream_worker():
        try:
            asyncio.run(_run_stream_worker(stream_context, event_queue, stream_done))
        except Exception as exc:
            logger.error("Insights worker crashed: %s", type(exc).__name__, exc_info=crash_info(exc))
            event_queue.put(stream_event("error", {"message": str(exc)}))
            event_queue.put(stream_done)
        finally:
            release_stream_memory()

    def event_stream():
        worker = threading.Thread(target=run_stream_worker, daemon=True)
        worker.start()
        yield from stream_queue_events(event_queue, stream_done)

    response = StreamingHttpResponse(event_stream(), content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response
