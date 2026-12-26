"""Explicit, code-enforced ask-versus-act decision logic for the Genie agent."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from backend.models import DietEnum, VegTypeEnum

_AMBIGUOUS_REFERENCE_RE = re.compile(
    r"^\s*(make it (two|three|four|five|\d+)|same again|order (that|it|this)|add (that|it|this)|double it|repeat( it| order)?)\s*[.!?]*\s*$",
    re.IGNORECASE,
)

_VAGUE_REQUEST_RE = re.compile(
    r"^\s*(something( nice| good| tasty| light)?|anything( nice| good)?|food|dinner|lunch|breakfast|snacks?|surprise me|hungry|i am hungry|help me order|what should i eat)\s*[.!?]*\s*$",
    re.IGNORECASE,
)

_USER_CONFIRM_RE = re.compile(
    r"\b(confirm|confirmed|yes,?\s*(please\s*)?(place|order|confirm|go ahead|do it)|haan,?\s*(order\s*karo|confirm(\s*karo)?|kar\s*do|bhej\s*do)|place\s+(the\s+)?order|go\s+ahead|proceed\s+to\s+order)\b",
    re.IGNORECASE,
)

_NEGATION_RE = re.compile(
    r"\b(do\s+not|don'?t|never|cancel|wait|hold\s+on|stop|no\b|nahi\b|mat\b)",
    re.IGNORECASE,
)


class MatchingDishOption(BaseModel):
    dish_id: str
    name: str
    restaurant_id: str
    price_rupees: int


class AgentDecisionState(BaseModel):
    """Structured turn state passed to `should_ask_clarifying_question`."""

    user_message: str
    has_restaurant_context: bool = False
    has_cart_items: bool = False
    matching_dishes: list[MatchingDishOption] = Field(default_factory=list)
    diet: DietEnum = DietEnum.veg
    allergens: list[str] = Field(default_factory=list)
    requested_dish_name: str | None = None
    requested_dish_veg_type: VegTypeEnum | None = None
    requested_dish_jain_friendly: bool | None = None
    requested_dish_allergens: list[str] = Field(default_factory=list)
    estimated_total_rupees: int | None = None
    budget_rupees: int | None = None
    requires_restaurant_choice: bool = False


class ClarificationDecision(BaseModel):
    """Result of the explicit ask-versus-act check."""

    should_ask: bool
    reason: str | None = None
    question: str | None = None


def user_confirmed_in_message(message: str) -> bool:
    """Return True only when the user's latest message clearly confirms ordering."""
    if not message or not message.strip():
        return False
    if _NEGATION_RE.search(message):
        return False
    return bool(_USER_CONFIRM_RE.search(message))


def should_ask_clarifying_question(state: AgentDecisionState) -> ClarificationDecision:
    """Decide explicitly in code whether to ask one clarifying question or act.

    Checks in priority order:
      1. Vague request with no actionable dish/cuisine/restaurant detail.
      2. Ambiguous reference (e.g. "make it two") with no cart/restaurant context.
      3. Diet or allergen conflict between user profile and requested dish.
      4. Budget conflict (estimated total strictly exceeds user budget).
      5. Missing restaurant choice when multiple restaurants could apply.
      6. Multiple matching dishes whose choice meaningfully changes the outcome.
      7. Otherwise act (should_ask=False).
    """
    text = (state.user_message or "").strip()

    # 1. Vague request
    if not text or _VAGUE_REQUEST_RE.match(text):
        return ClarificationDecision(
            should_ask=True,
            reason="vague_request",
            question="What cuisine or dish are you in the mood for, and what budget (in ₹) would you like to stay under?",
        )

    # 2. Ambiguous pronoun/quantity reference with no context
    if _AMBIGUOUS_REFERENCE_RE.match(text) and not (state.has_cart_items or state.has_restaurant_context):
        return ClarificationDecision(
            should_ask=True,
            reason="ambiguous_reference",
            question="Which dish and restaurant would you like me to update or order?",
        )

    # 3a. Allergen conflict
    user_allergens = {a.strip().lower() for a in state.allergens if a and a.strip()}
    dish_allergens = {a.strip().lower() for a in state.requested_dish_allergens if a and a.strip()}
    shared_allergens = sorted(user_allergens & dish_allergens)
    if shared_allergens:
        label = state.requested_dish_name or "That dish"
        allergen_str = ", ".join(shared_allergens)
        return ClarificationDecision(
            should_ask=True,
            reason="allergen_conflict",
            question=f"{label} contains {allergen_str}, which is in your allergen list. Would you like a safe alternative instead?",
        )

    # 3b. Diet conflict
    if state.requested_dish_veg_type is not None:
        diet_conflict: str | None = None
        if state.diet == DietEnum.jain and (
            state.requested_dish_veg_type != VegTypeEnum.veg
            or state.requested_dish_jain_friendly is False
        ):
            diet_conflict = "is not Jain-friendly"
        elif state.diet == DietEnum.veg and state.requested_dish_veg_type != VegTypeEnum.veg:
            diet_conflict = f"is {state.requested_dish_veg_type.value} and conflicts with your veg diet"
        elif state.diet == DietEnum.eggetarian and state.requested_dish_veg_type == VegTypeEnum.nonveg:
            diet_conflict = "is nonveg and conflicts with your eggetarian diet"

        if diet_conflict:
            label = state.requested_dish_name or "That dish"
            return ClarificationDecision(
                should_ask=True,
                reason="diet_conflict",
                question=f"{label} {diet_conflict}. Would you like me to suggest a safe option instead?",
            )

    # 4. Budget conflict
    if (
        state.budget_rupees is not None
        and state.estimated_total_rupees is not None
        and state.estimated_total_rupees > state.budget_rupees
    ):
        return ClarificationDecision(
            should_ask=True,
            reason="budget_conflict",
            question=(
                f"This comes to about ₹{state.estimated_total_rupees}, which is above your "
                f"₹{state.budget_rupees} budget. Would you like to proceed anyway or pick a cheaper option?"
            ),
        )

    # 5. Missing restaurant choice
    if state.requires_restaurant_choice and not state.has_restaurant_context:
        return ClarificationDecision(
            should_ask=True,
            reason="missing_restaurant",
            question="Which restaurant would you like to order from?",
        )

    # 6. Multiple matching dishes that meaningfully change the outcome
    if len(state.matching_dishes) > 1:
        unique_signatures = {
            (d.restaurant_id, d.name, d.price_rupees) for d in state.matching_dishes
        }
        if len(unique_signatures) > 1:
            sample = ", ".join(
                f"{d.name} (₹{d.price_rupees})" for d in state.matching_dishes[:3]
            )
            return ClarificationDecision(
                should_ask=True,
                reason="multiple_matches",
                question=f"I found several matching options ({sample}). Which one would you like?",
            )

    # 7. Clear & conflict-free -> act!
    return ClarificationDecision(should_ask=False)
