from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Angle = Literal["news", "academic", "web"]


class SubQuestion(BaseModel):
    question: str = Field(description="A focused, searchable sub-question")
    angle: Angle = Field(default="web", description="news for recent events, academic for research, web otherwise")


class Plan(BaseModel):
    sub_questions: list[SubQuestion]


class Finding(BaseModel):
    claim: str = Field(description="One factual statement, with numbers and dates where available")
    source_index: int = Field(description="Number of the source that states this claim")


class Findings(BaseModel):
    findings: list[Finding] = Field(default_factory=list)


class Verdict(BaseModel):
    claim_id: int
    supported: bool = Field(description="True only if the cited source text supports the claim")
    reason: str = ""


class Verification(BaseModel):
    verdicts: list[Verdict] = Field(default_factory=list)


class Critique(BaseModel):
    score: int = Field(ge=1, le=10)
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(
        default_factory=list, description="Searchable questions that would fill the most important gaps"
    )
