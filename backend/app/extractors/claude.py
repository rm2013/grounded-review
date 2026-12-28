"""Optional Anthropic Claude extractor.

This is the only module that talks to a paid external API. It is never used
unless EXTRACTOR=claude. Both ANTHROPIC_API_KEY and MODEL_NAME must be set;
the model name is never hardcoded or defaulted here.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import httpx

from app.config import prompts_dir
from app.core import FIELDS
from app.models import ExtractedField, ExtractionResult, ExtractedValue, FieldProvenance, SourceSpan

ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"


class ExtractorConfigurationError(RuntimeError):
    """Raised when optional Claude mode is selected without required settings."""


class ClaudeExtractor:
    name = "claude"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model_name: str | None = None,
        prompt_path: Path | str | None = None,
        timeout: float = 60.0,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("ANTHROPIC_API_KEY", "")
        self.model_name = model_name if model_name is not None else os.getenv("MODEL_NAME", "")
        if not self.api_key:
            raise ExtractorConfigurationError(
                "ANTHROPIC_API_KEY is required when EXTRACTOR=claude. Offline demo mode is EXTRACTOR=mock."
            )
        if not self.model_name:
            raise ExtractorConfigurationError(
                "MODEL_NAME is required when EXTRACTOR=claude. No model name is hardcoded or defaulted."
            )
        if prompt_path or os.getenv("LLM_PROMPT_PATH"):
            selected_prompt = prompt_path or os.getenv("LLM_PROMPT_PATH")
        else:
            # Use the newest accepted prompt version when the learning loop
            # has rendered one; otherwise the committed baseline prompt.
            learned = prompts_dir() / "llm_extract_v2.md"
            selected_prompt = learned if learned.exists() else (prompts_dir() / "llm_extract_v1.md")
        self.prompt_path = Path(selected_prompt)
        if not self.prompt_path.exists():
            raise ExtractorConfigurationError(f"Prompt file not found: {self.prompt_path}")
        self.prompt = self.prompt_path.read_text(encoding="utf-8")
        self.timeout = timeout
        self.version = self.prompt_path.stem

    @staticmethod
    def _parse_json(text: str) -> dict[str, Any]:
        cleaned = text.strip()
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start == -1 or end == -1 or end <= start:
                raise RuntimeError("Claude response did not contain a JSON object")
            parsed = json.loads(cleaned[start : end + 1])
        if not isinstance(parsed, dict):
            raise RuntimeError("Claude response JSON was not an object")
        return parsed

    @staticmethod
    def _span(value: Any) -> SourceSpan | None:
        if not isinstance(value, dict):
            return None
        quote = value.get("quote")
        section = value.get("section")
        if quote is None or not str(quote).strip():
            return None
        return SourceSpan(quote=str(quote), section=str(section or "Unspecified"))

    def _call(self, document: str) -> dict[str, Any]:
        user_content = (
            f"{self.prompt}\n\n"
            "Extract the fields from this synthetic credit agreement excerpt.\n\n"
            f"<document>\n{document}\n</document>"
        )
        payload = {
            "model": self.model_name,
            "max_tokens": 2048,
            "messages": [{"role": "user", "content": user_content}],
        }
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }
        response = httpx.post(
            ANTHROPIC_MESSAGES_URL, headers=headers, json=payload, timeout=self.timeout
        )
        if response.status_code >= 400:
            raise RuntimeError(
                f"Claude API request failed with HTTP {response.status_code}: {response.text[:400]}"
            )
        data = response.json()
        text = "".join(
            block.get("text", "")
            for block in data.get("content", [])
            if isinstance(block, dict) and block.get("type") == "text"
        )
        if not text.strip():
            raise RuntimeError("Claude API response contained no text")
        return self._parse_json(text)

    def extract(self, document: str) -> ExtractionResult:
        raw_fields = self._call(document)
        fields_obj = raw_fields.get("fields") if isinstance(raw_fields.get("fields"), dict) else raw_fields
        provenance = FieldProvenance(origin="model", extractor=self.name, version=self.version)
        fields: dict[str, ExtractedField] = {}
        for field in FIELDS:
            item = fields_obj.get(field) if isinstance(fields_obj, dict) else None
            if not isinstance(item, dict):
                fields[field] = ExtractedField(provenance=provenance)
                continue
            value = item.get("value")
            value = None if value is None else str(value).strip() or None
            try:
                confidence = float(item.get("confidence", 0.0) or 0.0)
            except (TypeError, ValueError):
                confidence = 0.0
            confidence = max(0.0, min(1.0, confidence))
            alternatives: list[ExtractedValue] = []
            for alt in item.get("alternatives") or []:
                if not isinstance(alt, dict) or alt.get("value") is None:
                    continue
                alternatives.append(
                    ExtractedValue(value=str(alt["value"]), source_span=self._span(alt.get("source_span")))
                )
            fields[field] = ExtractedField(
                value=value,
                confidence=confidence if value is not None else 0.0,
                source_span=self._span(item.get("source_span")) if value is not None else None,
                alternatives=alternatives,
                provenance=provenance,
            )
        return ExtractionResult(
            extractor=self.name,
            extractor_version=self.version,
            fields=fields,
        )
