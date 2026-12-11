"""
SIMULATED AI provider for testing outages, slowness and fallback.
It speaks a simplified OpenAI chat format. It does NOT call any real AI.

Run:  uvicorn server:app --port 9000      (from the fake-provider folder)
Control a model's behaviour at http://localhost:9000/docs -> POST /control/{model}
"""
import asyncio
import json
import time
import uuid
from typing import Literal

from fastapi import FastAPI
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

app = FastAPI(title="Fake AI Provider (SIMULATED)")

Mode = Literal["ok", "slow", "hang", "error400", "error401", "error429", "error500", "error503", "midstream_fail"]

modes: dict[str, str] = {}  # model name -> current mode (default "ok")
call_counts: dict[str, int] = {}  # model name -> how many requests it received


class ControlBody(BaseModel):
    mode: Mode


@app.post("/control/reset")
async def reset():
    modes.clear()
    call_counts.clear()
    return {"status": "reset"}


@app.post("/control/{model}")
async def set_mode(model: str, body: ControlBody):
    modes[model] = body.mode
    return {"model": model, "mode": body.mode}


@app.get("/control")
async def get_modes():
    return {"modes": modes, "call_counts": call_counts}


@app.post("/v1/chat/completions")
async def chat(body: dict):
    model = body.get("model", "unknown")
    call_counts[model] = call_counts.get(model, 0) + 1
    mode = modes.get(model, "ok")

    if mode == "hang":
        await asyncio.sleep(120)  # longer than any gateway timeout
    elif mode == "slow":
        await asyncio.sleep(2)
    elif mode.startswith("error"):
        status = int(mode.removeprefix("error"))
        return JSONResponse(status_code=status, content={"error": {"message": f"simulated {status}"}})

    messages = body.get("messages", [])
    input_tokens = sum(len(str(m.get("content", "")).split()) for m in messages)
    output_tokens = 12

    if body.get("stream"):
        return StreamingResponse(
            _stream(model, input_tokens, fail_midway=(mode == "midstream_fail")),
            media_type="text/event-stream",
        )
    if mode == "midstream_fail":
        return JSONResponse(status_code=500, content={"error": {"message": "simulated 500"}})

    return {
        "id": f"fake-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": f"[SIMULATED] Hello from {model}."},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": input_tokens,
            "completion_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        },
    }


async def _stream(model: str, input_tokens: int, fail_midway: bool):
    """OpenAI-style SSE: a few text chunks, then a usage chunk, then [DONE]."""
    words = ["[SIMULATED]", " Hello", " from", f" {model}", " -", " streamed", " reply."]
    for i, word in enumerate(words):
        if fail_midway and i == 3:
            raise RuntimeError("simulated crash in the middle of a stream")  # connection drops
        chunk = {"choices": [{"index": 0, "delta": {"content": word}, "finish_reason": None}]}
        yield f"data: {json.dumps(chunk)}\n\n"
        await asyncio.sleep(0.05)
    yield f"data: {json.dumps({'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}]})}\n\n"
    usage = {"prompt_tokens": input_tokens, "completion_tokens": 12, "total_tokens": input_tokens + 12}
    yield f"data: {json.dumps({'choices': [], 'usage': usage})}\n\n"
    yield "data: [DONE]\n\n"
