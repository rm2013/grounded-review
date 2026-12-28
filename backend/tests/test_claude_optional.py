import pytest

from app.extractors.claude import ClaudeExtractor, ExtractorConfigurationError


def test_claude_mode_requires_api_key_and_model_name():
    with pytest.raises(ExtractorConfigurationError):
        ClaudeExtractor(api_key="", model_name="")
    with pytest.raises(ExtractorConfigurationError):
        ClaudeExtractor(api_key="test-key", model_name="")
    with pytest.raises(ExtractorConfigurationError):
        ClaudeExtractor(api_key="", model_name="test-model")


def test_claude_mode_uses_supplied_model_name_and_prompt_without_network(tmp_path):
    prompt = tmp_path / "llm_extract_v1.md"
    prompt.write_text("SYNTHETIC PROMPT", encoding="utf-8")
    extractor = ClaudeExtractor(
        api_key="test-key", model_name="a-model-name-from-env", prompt_path=prompt
    )
    assert extractor.model_name == "a-model-name-from-env"
    assert extractor.prompt == "SYNTHETIC PROMPT"
    assert extractor.version == "llm_extract_v1"
