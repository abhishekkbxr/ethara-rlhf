import logging

from django.conf import settings


logger = logging.getLogger(__name__)


class DSPYXAIClient:
    """Minimal DSPy client wrapper for xAI text completions."""

    def __init__(self):
        self.api_key = getattr(settings, "GROK_API_KEY", "")
        self.model = getattr(settings, "XAI_MODEL", "xai/grok-4-1-fast-non-reasoning")
        self.api_base = getattr(settings, "XAI_API_BASE", "https://api.x.ai/v1")
        self.timeout = int(getattr(settings, "XAI_TIMEOUT_SECONDS", 60))

    def complete(self, *, system_prompt, user_prompt, temperature=0.2, max_tokens=800):
        if not self.api_key:
            raise ValueError("GROK_API_KEY is required for xAI completions.")

        try:
            import dspy
        except Exception as exc:
            raise RuntimeError("dspy is required. Install dependency `dspy` to use xAI features.") from exc

        class TextCompletionSignature(dspy.Signature):
            """System prompt is set dynamically below."""

            user_prompt: str = dspy.InputField(desc="Prompt payload.")
            response: str = dspy.OutputField(desc="Final model response.")

        signature_instructions = str(system_prompt or "").strip() or "Answer the user prompt."
        TextCompletionSignature.__doc__ = signature_instructions

        predictor = dspy.Predict(TextCompletionSignature)
        lm = dspy.LM(
            model=self.model,
            api_key=self.api_key,
            api_base=self.api_base,
            temperature=float(temperature),
            max_tokens=int(max_tokens),
            timeout=self.timeout,
        )

        with dspy.context(lm=lm):
            result = predictor(user_prompt=str(user_prompt or ""))

        return str(getattr(result, "response", "") or "").strip()
