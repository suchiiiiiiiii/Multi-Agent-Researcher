PLANNER = """You are the lead researcher. Break the topic into {n} or fewer focused sub-questions
that together cover it: background, current state, key numbers, competing views, open problems.
Pick an angle per question: "news" for recent events, "academic" for research findings, "web" otherwise.
Today is {today}. Topic: {topic}"""

RESEARCHER = """Extract the facts that answer the sub-question from the numbered sources.
Rules: one fact per finding; keep numbers, dates and names exact; cite the source number that states it;
skip anything the sources do not state. Return at most 8 findings.

Sub-question: {question}

Sources:
{sources}"""

WRITER = """Write a research report on: {topic}

Use ONLY the findings below. Every factual sentence must end with the citation(s) of the findings it uses,
placed before the full stop, e.g. "Revenue grew 12% in 2025 [S3]." Use only citation ids that appear below.
Where sources disagree, say so and cite both.

Structure (Markdown):
## Introduction
## Key Findings  (3-6 subsections, each with a ### heading)
## Conclusion
Do not add a Sources section; it is appended automatically.

Sub-questions researched:
{questions}

Findings:
{findings}"""

VERIFIER = """You are a strict fact-checker. For each numbered claim, decide whether the text of its cited
source(s) supports it. A claim is supported only if the source states it or it follows directly.
Wrong numbers, dates, or stronger wording than the source = not supported.

Claims:
{claims}

Source excerpts:
{sources}"""

CRITIC = """You are a demanding research editor. Review the report on "{topic}".
Score it 1-10 for coverage of the topic, depth, balance and use of evidence (citations are already checked).
List concrete strengths and weaknesses, and up to {k} searchable follow-up questions that would fill
the most important gaps. Return no follow-up questions if the report is already strong.

Report:
{report}"""
