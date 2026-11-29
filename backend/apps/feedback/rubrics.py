import hashlib
import json
from dataclasses import asdict, dataclass

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


@dataclass(frozen=True)
class Dimension:
    key: str
    label: str
    weight: int
    criterion: str
    advice: str
    follow_up: str
    needs_source: bool = False


RELEVANCE = Dimension(
    "relevance",
    "Relevance",
    20,
    "Directly answers the question and addresses its constraints.",
    "Start with a direct response to the question before adding background.",
    "What is your direct answer to the main question?",
)
CLARITY = Dimension(
    "clarity",
    "Explanation clarity",
    15,
    "Explains the reasoning in an ordered and understandable way.",
    "State the approach first and explain the reasoning step by step.",
    "Can you walk through your reasoning in order?",
)
RUBRICS = {
    "technical": (
        Dimension(
            "correctness",
            "Technical correctness",
            35,
            "Makes accurate technical claims supported by the supplied reference.",
            "Compare your central claim with the cited passage and revise the mismatch.",
            "What makes that behavior correct in this case?",
            True,
        ),
        RELEVANCE,
        Dimension(
            "completeness",
            "Completeness",
            15,
            "Covers the requested parts and key conditions.",
            "List the requested parts and address each explicitly.",
            "Which condition or edge case could change your answer?",
        ),
        CLARITY,
        Dimension(
            "practice",
            "Practical understanding",
            15,
            "Applies the concept correctly to a concrete case or test.",
            "Add a small verified example and state what you would observe.",
            "How would you check the behavior with a small example?",
            True,
        ),
    ),
    "behavioral": (
        RELEVANCE,
        Dimension(
            "star",
            "Situation, Task, Action, Result",
            35,
            "Identifies the situation, task, candidate action and result.",
            "Give one sentence each for the situation, task, action and result.",
            "What was your task, and what did you personally do?",
        ),
        Dimension(
            "specificity",
            "Example specificity",
            25,
            "Describes concrete personal actions.",
            "Name one action you took and why you chose it.",
            "What specific action did you take?",
        ),
        Dimension(
            "outcomes",
            "Outcome explanation",
            20,
            "Explains a reported outcome and how it was observed.",
            "Describe the result and the evidence you used to assess it.",
            "How did you observe the result of your action?",
        ),
    ),
    "hr": (
        RELEVANCE,
        Dimension(
            "role_alignment",
            "Role alignment",
            30,
            "Links stated interests or preferences to the role described in the question.",
            "Connect one stated goal to a responsibility named in the question.",
            "Which responsibility connects to the goal you described?",
        ),
        Dimension(
            "support",
            "Support for stated preferences",
            35,
            "Supports stated preferences or goals with a concrete example.",
            "Add a concrete example from your own experience.",
            "Can you give an example that explains that preference?",
        ),
        CLARITY,
    ),
    "project_based": (
        RELEVANCE,
        Dimension(
            "contribution",
            "Individual contribution",
            25,
            "Distinguishes the candidate's reported contribution from the team's work.",
            "Separate your work from the team's overall result.",
            "Which part did you personally implement or decide?",
        ),
        Dimension(
            "decisions",
            "Decisions and trade-offs",
            25,
            "Names a decision and explains a constraint or alternative.",
            "Name a rejected alternative and the constraint that drove the choice.",
            "What alternative did you consider and why did you choose this one?",
        ),
        Dimension(
            "validation",
            "Validation and outcome",
            15,
            "Describes how the reported outcome was checked.",
            "Explain how you measured or tested the reported outcome.",
            "What evidence did you gather to validate the result?",
        ),
        CLARITY,
    ),
    "system_design": (
        Dimension(
            "requirements",
            "Requirements and constraints",
            15,
            "Identifies scope, workload and success criteria.",
            "State the workload and one measurable requirement.",
            "Which requirement most affects your design?",
        ),
        Dimension(
            "feasibility",
            "Architectural feasibility",
            30,
            "Proposes a coherent design whose technical claims match the supplied sources.",
            "Connect the proposed mechanism to the requirement and check the reference.",
            "How do requests and data move through your design?",
            True,
        ),
        Dimension(
            "tradeoffs",
            "Design trade-offs",
            20,
            "Compares alternatives against specific constraints.",
            "Compare two options against the same constraint.",
            "What trade-off would make you choose a different design?",
        ),
        Dimension(
            "reliability",
            "Scale and reliability",
            20,
            "Explains a plausible failure mode and a grounded response.",
            "Pick one failure mode and describe how you would detect and handle it.",
            "What happens when a dependency fails?",
            True,
        ),
        CLARITY,
    ),
}
ANCHORS = [
    "0 — absent, off-topic or materially incorrect",
    "1 — minimal evidence with substantial gaps",
    "2 — partial evidence or reasoning with important gaps",
    "3 — relevant and mostly complete, with minor gaps",
    "4 — clear, specific and complete within the question scope",
]


def make_rubric(interview_type, *, use_config=True):
    # Resume-based prompts are assessed as reports of a candidate's own work.
    key = "project_based" if interview_type == "resume_based" else interview_type
    dimensions = [asdict(dimension) for dimension in RUBRICS[key]]
    overrides = settings.FEEDBACK_RUBRIC_WEIGHTS.get(key, {}) if use_config else {}
    for dimension in dimensions:
        dimension["weight"] = overrides.get(dimension["key"], dimension["weight"])
    definition = {"key": key, "anchors": ANCHORS, "dimensions": dimensions}
    digest = hashlib.sha256(json.dumps(definition, sort_keys=True).encode()).hexdigest()
    return {**definition, "version": f"1-{digest[:16]}"}


def validate_weights(weights):
    if not isinstance(weights, dict) or weights.keys() - RUBRICS.keys():
        raise ImproperlyConfigured("FEEDBACK_RUBRIC_WEIGHTS must map known rubric names.")
    for key, overrides in weights.items():
        allowed = {dimension.key for dimension in RUBRICS[key]}
        if (
            not isinstance(overrides, dict)
            or overrides.keys() - allowed
            or any(type(value) is not int or not 1 <= value <= 100 for value in overrides.values())
        ):
            raise ImproperlyConfigured(f"Invalid feedback rubric weights for {key}.")
    return weights
