from app.providers.base import (
    NormalizedResponse,
    ProviderAdapter,
    ProviderServerError,
    post_json,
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