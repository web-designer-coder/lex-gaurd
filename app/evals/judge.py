"""Optional model judge for synthetic grounding cases."""

import asyncio
import importlib
import json
import os

from pydantic import BaseModel, ConfigDict, Field


class JudgeScore(BaseModel):
    model_config = ConfigDict(extra="forbid")
    score: float = Field(ge=0, le=1)
    reason: str = Field(max_length=300)


class GroundingJudge:
    def __init__(self):
        self.model = os.environ.get("EVAL_JUDGE_MODEL", "")
        self.key = os.environ.get("EVAL_JUDGE_API_KEY", "")
        if not self.key or not self.model.startswith(("openai/", "anthropic/", "gemini/")):
            raise ValueError("Set EVAL_JUDGE_MODEL and EVAL_JUDGE_API_KEY for the judge")
        os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
        os.environ["LITELLM_TELEMETRY"] = "False"
        self.sdk = importlib.import_module("litellm")
        self.sdk.suppress_debug_info = True

    async def grade(self, question: str, evidence: str, answer: str) -> JudgeScore:
        messages = [
            {"role": "system", "content": (
                "Evaluate the answer for factual support and relevance to the question. "
                "Use only the supplied evidence. Score 1 for fully supported and relevant, "
                "0 for unsupported or irrelevant. Return JSON with score and a short reason."
            )},
            {"role": "user", "content": json.dumps({
                "question": question, "evidence": evidence, "answer": answer,
            })},
        ]
        async with asyncio.timeout(25):
            response = await self.sdk.acompletion(
                model=self.model, api_key=self.key, messages=messages, max_tokens=256,
                num_retries=0, timeout=25, caching=False,
                response_format={"type": "json_schema", "json_schema": {
                    "name": "grounding_score", "strict": True, "schema": JudgeScore.model_json_schema(),
                }}, **{"no-log": True},
            )
        return JudgeScore.model_validate_json(response.choices[0].message.content)
