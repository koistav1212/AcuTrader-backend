"""Structured LLM output shapes for the research desk. Never parsed from free text — bound
to the chat model via with_structured_output / bind_tools so the model must emit exactly
this shape."""
from typing import List, Literal

from pydantic import BaseModel, Field


class Finding(BaseModel):
    claim: str
    evidence_ids: List[str] = Field(default_factory=list)


class AnalystReport(BaseModel):
    findings: List[Finding] = Field(default_factory=list, max_length=5)
    gaps: List[str] = Field(default_factory=list)


class DeskAnswer(BaseModel):
    move_summary: str
    drivers: List[Finding] = Field(default_factory=list)  # causes of rises AND of falls
    risks: List[Finding] = Field(default_factory=list)
    confidence: Literal["low", "medium", "high"]
    gaps: List[str] = Field(default_factory=list)


class Review(BaseModel):
    approved: bool
    problems: List[str] = Field(default_factory=list)
