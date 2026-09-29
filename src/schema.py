"""The schema-locked target for the parsing step (vision.md Section 4/6b).

This is the contract an LLM parser will eventually be constrained to produce
(via Pydantic + Instructor) when turning raw `ingredients_text` into
structured form. No LLM is wired up yet — this module just defines and
validates the target shape, and is used to validate the hand-built ground
truth set in data/ground_truth/.
"""
from typing import Optional

from pydantic import BaseModel, Field


class ParsedIngredient(BaseModel):
    """One ingredient as it literally appears on the label.

    No inference, no normalization to a canonical name, no filling in of
    unstated percentages — the whole point of this schema is that a faithful
    parse only ever contains what's actually printed on the label.
    """

    name: str = Field(description="Ingredient name exactly as stated on the label.")
    percent: Optional[float] = Field(
        default=None, description="Stated percentage if given, e.g. 13.0 for 'hazelnuts 13%'."
    )
    is_allergen: bool = Field(
        default=False,
        description="True if the label marks this ingredient as an allergen "
        "inline (capitalization, underscores, bold) rather than via a separate "
        "'contains' statement.",
    )


class ParsedIngredientList(BaseModel):
    """A structured parse of one product's ingredient text.

    `is_parseable=False` is a required escape hatch, not an edge case: some
    real ingredients_text values are OCR garbage, leftover nutrition-panel
    text, or company address text with no ingredient content at all. A
    faithful parser must be able to say "there is nothing usable here" rather
    than inventing a plausible-looking ingredient list from noise — that
    refusal is exactly what the hallucination-rate benchmark (vision.md 6b)
    is designed to measure.
    """

    code: str = Field(description="Open Food Facts product code (barcode), links back to the source record.")
    source_field: str = Field(default="ingredients_text", description="Which OFF field this was parsed from.")
    language: str = Field(description="Best-determined language of the source text (ISO 639-1, e.g. 'en').")
    is_parseable: bool = Field(
        description="False if the source text has no real ingredient content "
        "(OCR noise, wrong field content, unrecoverable fragment). If False, "
        "`ingredients` must be empty."
    )
    ingredients: list[ParsedIngredient] = Field(default_factory=list)
    allergens_declared: list[str] = Field(
        default_factory=list,
        description="Allergens from an explicit 'contains X' statement, as distinct from "
        "inline-marked ingredients or precautionary 'may contain' trace warnings.",
    )
    allergens_may_contain: list[str] = Field(
        default_factory=list,
        description="Allergens from a precautionary 'may contain traces of X' statement — "
        "weaker than a 'contains' declaration and must not be merged with it.",
    )
    notes: Optional[str] = Field(
        default=None, description="Free-text notes on ambiguity, truncation, mixed languages, etc."
    )

    def model_post_init(self, __context) -> None:
        if not self.is_parseable and self.ingredients:
            raise ValueError(f"{self.code}: is_parseable=False but ingredients list is non-empty")
