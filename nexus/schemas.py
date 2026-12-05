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
    on_topic: bool = Field(default=True, description="False if the claim is not about the research topic")
    reason: str = ""


class Verification(BaseModel):
    verdicts: list[Verdict] = Field(default_factory=list)


class Critique(BaseModel):
    score: int = Field(description="Overall quality from 1 (poor) to 10 (excellent)")
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    off_topic_sections: list[str] = Field(default_factory=list, description="Parts of the report not about the topic")
    weak_evidence: list[str] = Field(
        default_factory=list,
        description="Key numbers or claims that rest only on blogs, vendor pages or market-report sites")
    follow_up_questions: list[str] = Field(
        default_factory=list, description="Searchable questions that would fill the most important gaps"
    )
