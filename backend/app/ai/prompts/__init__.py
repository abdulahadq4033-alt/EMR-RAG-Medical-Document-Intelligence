"""Versioned prompt templates for evidence-constrained EMR summarization."""

from app.ai.prompts.grounded_emr import (
    GROUNDED_SYSTEM_PROMPT,
    PROMPT_VERSION,
    build_grounded_user_prompt,
)

__all__ = [
    "GROUNDED_SYSTEM_PROMPT",
    "PROMPT_VERSION",
    "build_grounded_user_prompt",
]
