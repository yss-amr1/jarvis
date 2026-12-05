"""Minimal async client for the local Ollama server."""
from __future__ import annotations

import base64
import re

import aiohttp


class OllamaClient:
    def __init__(self, base: str = "http://127.0.0.1:11434", timeout: float = 900) -> None:
        self.base = base.rstrip("/")
        self.timeout = aiohttp.ClientTimeout(total=timeout)

    async def _tags(self) -> list[str]:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as s:
            async with s.get(f"{self.base}/api/tags") as r:
                r.raise_for_status()
                return [m["name"] for m in (await r.json()).get("models", [])]

    async def available(self) -> bool:
        try:
            await self._tags()
            return True
        except Exception:
            return False

    async def has_model(self, name: str) -> bool:
        try:
            tags = await self._tags()
        except Exception:
            return False
        return name in tags or f"{name}:latest" in tags

    async def _post(self, path: str, payload: dict) -> dict:
        async with aiohttp.ClientSession(timeout=self.timeout) as s:
            async with s.post(f"{self.base}{path}", json=payload) as r:
                r.raise_for_status()
                return await r.json()

    async def generate(self, model: str, prompt: str, images: list[bytes] | None = None, think: bool = False,
                       num_ctx: int = 8192) -> str:
        payload = {"model": model, "prompt": prompt, "stream": False, "think": think,
                   "options": {"num_ctx": num_ctx, "temperature": 0.2}}
        if images:
            payload["images"] = [base64.b64encode(b).decode() for b in images]
        data = await self._post("/api/generate", payload)
        return re.sub(r"<think>.*?</think>", "", data.get("response", ""), flags=re.S).strip()

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        data = await self._post("/api/embed", {"model": model, "input": texts})
        return data["embeddings"]
