"""Server-side tool loop for stateless REST API chat completions.

A request without a ``chat_id`` has no chat to persist tool calls into and no
WebSocket event emitter, so the normal middleware loop cannot run.  This module
runs tool calls eagerly in the request context, feeds the results back to the
model, and returns the final response (or streams it).  Chat-backed requests
keep the existing emitter/UI loop.

The loop is enabled by default for stateless requests and can be opted out with
``tool_loop: "client"`` (the caller then receives raw ``tool_calls`` and runs
them itself).

Tool results stay internal to the model context.  ``sources``, ``files``,
``embeds`` and an opt-in ``tool_trace`` are returned as compact top-level data
via the existing ``events`` mechanism; no raw tool messages are exposed.
"""

from __future__ import annotations

import logging
import time
from uuid import uuid4

from starlette.responses import StreamingResponse

from open_webui.env import CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS
from open_webui.utils.chat import generate_chat_completion
from open_webui.utils.files import get_file_url_from_base64, get_image_base64_from_url
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.rest_tool_helpers import (
    MAX_SOURCES,
    MAX_TRACE_ENTRIES,
    _add_event,
    _append_trace,
    _compact_file,
    _compact_source,
    _files_manifest,
    _tool_trace_entry,
    _trace_limits,
    _trace_mode,
    filter_stateless_tools,
)
from open_webui.utils.middleware import (
    _split_tool_calls,
    execute_tool_call,
    get_citation_source_from_tool_result,
    process_tool_result,
    resolve_request_inline_svg_char_budget,
    tool_result_content,
)
from open_webui.utils.misc import is_model_viewable_image

log = logging.getLogger(__name__)

CITATION_TOOLS = {
    'fetch_url',
    'view_file',
    'view_knowledge_file',
    'query_knowledge_files',
    'query_chat_files',
}


# Interactive / client-side tools cannot run in a stateless request.  They are
# removed before the model is offered tools, so the model neither sees nor calls
# them.
def _message_and_calls(response: dict) -> tuple[dict, list[dict]]:
    choices = response.get('choices') or []
    if choices:
        message = choices[0].get('message') or {}
        calls = message.get('tool_calls') or []
        if calls:
            return message, _ensure_call_ids(_split_tool_calls(calls))
        return message, []

    # Responses API shape, in case a provider returns it unconverted.
    output = response.get('output') or []
    content_parts: list[str] = []
    calls: list[dict] = []
    for item in output:
        if not isinstance(item, dict):
            continue
        if item.get('type') == 'message':
            for part in item.get('content') or []:
                if isinstance(part, dict) and part.get('type') == 'output_text':
                    content_parts.append(part.get('text', ''))
        elif item.get('type') == 'function_call':
            arguments = item.get('arguments', '{}')
            if not isinstance(arguments, str):
                arguments = JSONCodec.dumps(arguments)
            calls.append(
                {
                    'id': item.get('call_id') or item.get('id') or '',
                    'type': 'function',
                    'function': {
                        'name': item.get('name', ''),
                        'arguments': arguments,
                    },
                }
            )
    message = {
        'role': 'assistant',
        'content': ''.join(content_parts),
        **({'tool_calls': calls} if calls else {}),
    }
    return message, _ensure_call_ids(_split_tool_calls(calls))


def _ensure_call_ids(calls: list[dict]) -> list[dict]:
    for call in calls:
        call.setdefault('type', 'function')
        if not call.get('id'):
            call['id'] = f'call_{uuid4().hex[:24]}'
    return calls


def _content_text(message: dict) -> str:
    content = message.get('content')
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and part.get('type') in ('text', 'output_text'):
                parts.append(part.get('text', ''))
        return ''.join(parts)
    return '' if content is None else str(content)


def _synthesized_stream(response: dict):
    """Emit a final non-streaming answer as Chat Completions SSE.

    Tool turns must be non-streaming so their calls can be inspected.  Rather
    than pay for a second LLM call just to stream the answer we already have,
    wrap that answer in the public Chat Completions event shape.
    """
    choices = response.get('choices') or []
    message = (choices[0].get('message') or {}) if choices else {}
    content = _content_text(message)
    finish_reason = (choices[0].get('finish_reason') if choices else None) or 'stop'
    created = int(time.time())
    chunk_id = response.get('id') or f'chatcmpl-{uuid4().hex}'
    model = response.get('model', '')

    def chunk(delta: dict, finish: str | None = None, **extra) -> str:
        return (
            'data: '
            + JSONCodec.dumps(
                {
                    'id': chunk_id,
                    'object': 'chat.completion.chunk',
                    'created': created,
                    'model': model,
                    'choices': [
                        {
                            'index': 0,
                            'delta': delta,
                            'finish_reason': finish,
                        }
                    ],
                    **extra,
                },
                ensure_ascii=False,
            )
            + '\n\n'
        )

    async def events():
        yield chunk({'role': 'assistant'})
        if content:
            yield chunk({'content': content})
        yield chunk({}, finish_reason, **({'usage': response['usage']} if response.get('usage') else {}))
        yield 'data: [DONE]\n\n'

    return StreamingResponse(events(), media_type='text/event-stream')


def _assistant_message(message: dict, calls: list[dict]) -> dict:
    assistant = {
        'role': 'assistant',
        'content': message.get('content') or '',
        'tool_calls': calls,
    }
    for key in ('reasoning_content', 'reasoning', 'reasoning_details'):
        if message.get(key) is not None:
            assistant[key] = message[key]
    return assistant


async def _store_image_url(
    request,
    url: str,
    metadata: dict,
    user,
) -> tuple[str | None, bool]:
    """Store an inline image so it can be returned as a URL, not a data URI."""
    if not isinstance(url, str) or not url.startswith('data:'):
        return url, False
    if not url.startswith('data:image/'):
        return None, True
    stored = await get_file_url_from_base64(
        request,
        url,
        {key: metadata.get(key) for key in ('chat_id', 'message_id', 'session_id')},
        user,
    )
    return (stored or None), stored is None


async def _provider_image_url(url: str, user) -> str | None:
    """Return the image URL a model provider accepts.

    OpenAI-compatible providers take a ``data:`` URI or an absolute http(s) URL.
    A stored upload (``/api/v1/files/<id>/content``) or a bare file id is
    resolved to a data URI; an unresolvable image stays display-only.
    """
    if not isinstance(url, str) or not url:
        return None
    if url.startswith('data:image/') or url.startswith(('http://', 'https://')):
        return url

    base64_url = await get_image_base64_from_url(url, user=user)
    if base64_url:
        return base64_url

    log.warning('Tool image is not provider-compatible; keeping it display-only: %s', url)
    return None


async def run_rest_tool_loop(
    request,
    form_data: dict,
    user,
    metadata: dict,
    model: dict,
    events: list,
):
    """Run native tool calls for a stateless API request and return the response."""
    blocked = filter_stateless_tools(form_data, metadata)
    if blocked:
        log.info('Stateless API: hid %d interactive/client-side tool(s)', len(blocked))

    trace_mode = _trace_mode(metadata)
    trace_entry_limit, trace_total_limit = _trace_limits(metadata)
    citations_enabled = (model.get('info', {}).get('meta', {}).get('capabilities') or {}).get('citations', True)
    vision_enabled = (model.get('info', {}).get('meta', {}).get('capabilities') or {}).get('vision', True)

    original_stream = bool(form_data.get('stream'))
    tool_trace: list[dict] = []
    trace_bytes = 0
    trace_truncated = False
    sources: list[dict] = []
    files_out: list[dict] = []
    embeds_out: list[str] = []

    max_iterations = getattr(
        request.state,
        'max_tool_call_iterations',
        CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS,
    )
    if max_iterations is None:
        max_iterations = 256

    executed_calls = 0
    final_response = None

    while True:
        form_data['stream'] = False
        response = await generate_chat_completion(request, form_data, user)
        if not isinstance(response, dict):
            return response

        message, calls = _message_and_calls(response)
        if not calls:
            # The response already holds the final answer; do not call the
            # provider again just to stream or return it.
            final_response = response
            break

        if executed_calls >= max_iterations:
            log.warning('Stateless API tool-call limit reached (%s)', max_iterations)
            form_data.pop('tools', None)
            metadata['tools'] = {}
            form_data['messages'].append(
                {
                    'role': 'system',
                    'content': (
                        'The tool-call limit for this request was reached. '
                        'Answer the user with the information you already have, '
                        'without calling more tools.'
                    ),
                }
            )
            trace_truncated = True
            form_data['stream'] = False
            final_response = await generate_chat_completion(request, form_data, user)
            break

        form_data['messages'].append(_assistant_message(message, calls))
        inline_svg_char_budget = resolve_request_inline_svg_char_budget(request, model)
        image_urls: list[str] = []

        for call in calls:
            started = time.monotonic()
            name = call.get('function', {}).get('name', '')
            # Since 0.12.5 execute_tool_call takes the flattened item shape
            # (name/arguments/call_id), while the provider's tool call keeps the
            # OpenAI function.name. Keep the original for the trace and history.
            execution_call = {
                **call,
                'name': name,
                'arguments': call.get('function', {}).get('arguments', '{}'),
                'call_id': call.get('id', ''),
            }
            params, result, tool, tool_type, direct_tool = await execute_tool_call(
                form_data, metadata, None, execution_call
            )

            if result is None and tool is None:
                result = (
                    'Error: Tool call arguments could not be parsed. The model generated '
                    f'malformed or incomplete JSON for `{name}`.'
                )

            tool_result_files: list[dict] = []
            tool_result_embeds: list[str] = []
            if tool is not None:
                result, tool_result_files, tool_result_embeds = await process_tool_result(
                    request,
                    name,
                    result,
                    tool_type,
                    direct_tool,
                    metadata,
                    user,
                    inline_svg_char_budget=inline_svg_char_budget,
                )

            if citations_enabled and name in CITATION_TOOLS and result:
                try:
                    sources.extend(
                        get_citation_source_from_tool_result(
                            tool_name=name,
                            tool_params=params,
                            tool_result=result,
                            tool_id=tool.get('tool_id', '') if tool else '',
                        )
                    )
                except Exception:
                    log.exception('Error extracting citation source from %s', name)

            if tool_result_embeds:
                embeds_out.extend(tool_result_embeds)

            compact_files: list[dict] = []
            for file_item in tool_result_files:
                file_item = dict(file_item)
                original_url = file_item.get('url')
                # Decide viewability from the original (data-URI) URL: the
                # stored URL below is for the files manifest / display only.
                model_image = vision_enabled and file_item.get('type') == 'image' and is_model_viewable_image(file_item)
                model_image_url = None
                if isinstance(original_url, str) and original_url.startswith('data:'):
                    stored, inline_only = await _store_image_url(request, original_url, metadata, user)
                    if stored:
                        file_item['url'] = stored
                    else:
                        file_item.pop('url', None)
                        if inline_only:
                            file_item['inline'] = True

                    if model_image:
                        # The provider needs the inline bytes; a stored URL is
                        # a relative path it rejects.
                        model_image_url = original_url
                elif model_image and original_url:
                    model_image_url = await _provider_image_url(original_url, user)

                if model_image_url:
                    image_urls.append(model_image_url)

                compact = _compact_file(file_item)
                compact_files.append(compact)
                files_out.append(compact)

            content = tool_result_content(result)
            if compact_files:
                content += _files_manifest(compact_files)

            call_id = call.get('id', '')
            form_data['messages'].append(
                {
                    'role': 'tool',
                    'tool_call_id': call_id,
                    'content': content,
                }
            )

            if trace_mode != 'none':
                entry = _tool_trace_entry(
                    call,
                    params,
                    result,
                    trace_mode,
                    started,
                    trace_entry_limit,
                )
                if len(tool_trace) >= MAX_TRACE_ENTRIES:
                    trace_truncated = True
                else:
                    trace_bytes, omitted = _append_trace(tool_trace, entry, trace_total_limit, trace_bytes)
                    trace_truncated = trace_truncated or omitted

        if image_urls:
            form_data['messages'].append(
                {
                    'role': 'user',
                    'content': [
                        {
                            'type': 'text',
                            'text': 'Images from the tool results above:',
                        },
                        *[
                            {
                                'type': 'image_url',
                                'image_url': {'url': url},
                            }
                            for url in image_urls
                        ],
                    ],
                }
            )

        executed_calls += len(calls)

    if sources:
        compact_sources = [
            compact for source in sources[:MAX_SOURCES] if (compact := _compact_source(source)) is not None
        ]
        if compact_sources:
            _add_event(events, 'sources', compact_sources)

    if files_out:
        _add_event(events, 'files', files_out)

    if embeds_out:
        _add_event(events, 'embeds', embeds_out)

    if trace_mode != 'none' and (tool_trace or trace_truncated):
        events.append(
            {
                'tool_trace': tool_trace,
                'tool_trace_truncated': trace_truncated,
            }
        )

    if not original_stream:
        return final_response

    if not isinstance(final_response, dict):
        return final_response
    return _synthesized_stream(final_response)
