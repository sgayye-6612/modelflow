import json

from app.providers.base import (
    NormalizedResponse,
    ProviderAdapter,
    ProviderServerError,
    StreamChunk,
    post_json,
    stream_lines,
)


class OllamaAdapter(ProviderAdapter):
    """Local Ollama server.  base_url example: http://localhost:11434"""

    async def chat(self, request, *, base_url, provider_model, api_key, timeout_s):
        options = {"num_predict": request.max_tokens}
        if request.temperature is not None:
            options["temperature"] = request.temperature
        payload = {
            "model": provider_model,
            "messages": request.messages,
            "stream": False,
            "options": options,
        }
        data = await post_json(self.client, f"{base_url}/api/chat", payload, {}, timeout_s)
        try:
            return NormalizedResponse(
                content=data["message"]["content"],
                input_tokens=int(data.get("prompt_eval_count", 0)),
                output_tokens=int(data.get("eval_count", 0)),
                finish_reason=data.get("done_reason"),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderServerError("Unexpected Ollama response shape") from exc

    async def stream(self, request, *, base_url, provider_model, api_key, timeout_s):
        options = {"num_predict": request.max_tokens}
        if request.temperature is not None:
            options["temperature"] = request.temperature
        payload = {"model": provider_model, "messages": request.messages, "stream": True, "options": options}
        # Ollama streams one JSON object per line (NDJSON), not SSE
        async for line in stream_lines(self.client, f"{base_url}/api/chat", payload, {}, timeout_s):
            try:
                data = json.loads(line)
            except ValueError as exc:
                raise ProviderServerError("Invalid JSON in Ollama stream") from exc
            if data.get("done"):
                yield StreamChunk(
                    input_tokens=int(data.get("prompt_eval_count", 0)),
                    output_tokens=int(data.get("eval_count", 0)),
                    finish_reason=data.get("done_reason"),
                )
            else:
                yield StreamChunk(text=(data.get("message") or {}).get("content", ""))
