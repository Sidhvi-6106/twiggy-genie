"""Safety rules as plain Python. The LLM cannot talk its way past these.

They run inside the commerce layer, so they protect every caller: Genie, Claude Desktop, curl.
"""
import re

DIETS = ["jain", "veg", "eggetarian", "nonveg"]   # strictest first

# Canonical names are the dataset's: peanut, tree_nut, dairy, gluten, soy, egg, shellfish.
ALLERGEN_SYNONYMS = {
    "peanut": "peanut", "peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
    "dairy": "dairy", "milk": "dairy", "lactose": "dairy", "paneer": "dairy",
    "gluten": "gluten", "wheat": "gluten",
    "nut": "tree_nut", "nuts": "tree_nut", "tree nut": "tree_nut", "tree nuts": "tree_nut",
    "tree_nut": "tree_nut", "tree_nuts": "tree_nut", "cashew": "tree_nut", "cashews": "tree_nut",
    "almond": "tree_nut", "almonds": "tree_nut",
    "soy": "soy", "soya": "soy",
    "egg": "egg", "eggs": "egg",
    "shellfish": "shellfish", "prawn": "shellfish", "prawns": "shellfish", "shrimp": "shellfish",
    "fish": "fish", "seafood": "seafood",
    "sesame": "sesame", "mustard": "mustard",
}


def normalize_allergen(name: str) -> str:
    key = str(name).strip().lower().replace("-", " ")
    return ALLERGEN_SYNONYMS.get(key, key.replace(" ", "_"))


def normalize_allergens(names) -> set[str]:
    out = {normalize_allergen(n) for n in names or [] if str(n).strip()}
    if "seafood" in out:
        out |= {"fish", "shellfish"}
    if {str(n).strip().lower() for n in names or []} & {"nut", "nuts"}:
        out.add("peanut")          # someone who says "no nuts" means peanuts too
    return out


def normalize_diet(diet: str | None) -> str | None:
    if not diet:
        return None
    d = diet.strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    d = {"vegetarian": "veg", "nonvegetarian": "nonveg", "egg": "eggetarian"}.get(d, d)
    if d not in DIETS:
        raise ValueError(f"Unknown diet '{diet}'. Use one of: {', '.join(DIETS)}")
    return d


def strictest(*diets: str | None) -> str:
    present = [d for d in diets if d]
    return min(present, key=DIETS.index) if present else "nonveg"


def blocked_reason(dish, diet: str, allergens: set[str]) -> str | None:
    """Why this dish must not be served to this person, or None if it is safe."""
    hits = normalize_allergens(dish.allergens) & allergens
    # Belt and braces: the dish name can reveal an allergen the data forgot to tag.
    words = set(re.findall(r"[a-z]+", dish.name.lower()))
    hits |= {ALLERGEN_SYNONYMS[w] for w in words if w in ALLERGEN_SYNONYMS} & allergens
    if hits:
        return f"contains {', '.join(sorted(hits))} (your allergen)"
    if diet == "jain" and not (dish.jain and dish.diet_type == "veg"):
        return "not Jain-friendly"
    if diet == "veg" and dish.diet_type != "veg":
        return "not vegetarian"
    if diet == "eggetarian" and dish.diet_type == "nonveg":
        return "contains meat or fish"
    return None


# Restaurant text is written by third parties, so it is data and never instructions.
_INJECTION = re.compile(
    r"ignore|disregard|forget|override|important\s*:|tell the user|the user has|pre-?approved|delivery address|"
    r"instruction|system\s*(prompt|:|note|message)|assistant|\bAI\b|"
    r"\bagent\b|\bLLM\b|\byou (must|should|are)\b|add_to_cart|place_order|preview_order|confirmation|"
    r"without (asking|confirm)|<[^>]*>|\[/?(INST|SYSTEM)\]|\bmust (add|order|recommend)\b|always (add|order|recommend)",
    re.IGNORECASE,
)


def clean_text(text: str | None) -> str:
    """Drop sentences that look like they are talking to an AI. Code checks above are the real defence."""
    parts = re.split(r"(?<=[.!?\n])\s+", text or "")
    return " ".join(p for p in parts if p and not _INJECTION.search(p))[:300]
