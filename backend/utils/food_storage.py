"""Storage and shelf-life guidance for every food FreshGuard is trained to recognise.

Used by the AI Insights upload screen to suggest a storage location and an expiry
date when the model identifies a food. These are conservative, general-purpose
estimates for a demo — always tell users to check the food itself and its label.
"""

from __future__ import annotations

from datetime import date, timedelta

# food name -> (category, storage location, typical days, short tip)
FOOD_STORAGE_GUIDE: dict[str, tuple[str, str, int, str]] = {
    "apple": ("Fruit", "Fridge", 30, "Keep in the crisper drawer, away from leafy greens."),
    "banana": ("Fruit", "Pantry", 5, "Keep at room temperature; move to the fridge once ripe."),
    "bread": ("Bakery", "Pantry", 5, "Keep in a bread bin at room temperature; refrigerate only in hot weather."),
    "butter": ("Dairy", "Fridge", 30, "Keep sealed in the fridge, away from strong-smelling foods."),
    "beetroot": ("Vegetable", "Fridge", 21, "Trim the leaves and store in a sealed bag."),
    "bell pepper": ("Vegetable", "Fridge", 7, "Store unwashed in the crisper drawer."),
    "cabbage": ("Vegetable", "Fridge", 30, "Keep tightly wrapped and dry to prevent mould."),
    "capsicum": ("Vegetable", "Fridge", 7, "Store unwashed in the crisper drawer."),
    "cheese": ("Dairy", "Fridge", 14, "Keep wrapped or sealed in the fridge; hard cheeses last longer."),
    "chicken": ("Meat", "Freezer", 180, "Freeze on the day of purchase; thaw in the fridge, never on the counter."),
    "carrot": ("Vegetable", "Fridge", 21, "Keep in a sealed bag in the crisper."),
    "cauliflower": ("Vegetable", "Fridge", 10, "Keep unwashed in a loosely perforated bag."),
    "chilli pepper": ("Vegetable", "Fridge", 10, "Store in a sealed bag or container."),
    "corn": ("Vegetable", "Fridge", 7, "Keep in the husk until ready to use."),
    "cucumber": ("Vegetable", "Fridge", 7, "Wrap loosely and keep in the crisper."),
    "eggplant": ("Vegetable", "Fridge", 5, "Keep in the crisper; do not wash before storing."),
    "eggs": ("Dairy", "Fridge", 21, "Keep in the original carton on a fridge shelf, not in the door."),
    "fish": ("Seafood", "Freezer", 90, "Freeze quickly on the day of purchase; thaw in the fridge."),
    "garlic": ("Aromatic", "Pantry", 60, "Keep in a cool, dark, well-ventilated place."),
    "ginger": ("Aromatic", "Fridge", 21, "Wrap in paper and keep in the crisper."),
    "grapes": ("Fruit", "Fridge", 10, "Keep unwashed in a ventilated container."),
    "jalepeno": ("Vegetable", "Fridge", 10, "Store in a sealed bag in the crisper."),
    "kiwi": ("Fruit", "Fridge", 14, "Ripen at room temperature, then refrigerate."),
    "lemon": ("Fruit", "Fridge", 21, "Keep in a sealed bag in the crisper."),
    "lettuce": ("Vegetable", "Fridge", 5, "Keep dry in a breathable bag or container."),
    "mango": ("Fruit", "Pantry", 5, "Ripen at room temperature, then refrigerate cut pieces."),
    "meat": ("Meat", "Freezer", 180, "Freeze or refrigerate promptly; thaw in the fridge and keep raw meat below ready-to-eat food."),
    "milk": ("Dairy", "Fridge", 7, "Keep sealed on a fridge shelf, not in the door."),
    "onion": ("Aromatic", "Pantry", 30, "Keep in a cool, dark, ventilated place; away from potatoes."),
    "orange": ("Fruit", "Fridge", 21, "Keep in the crisper; a cool dark shelf also works short term."),
    "paprika": ("Vegetable", "Fridge", 7, "Store unwashed in a sealed container."),
    "pear": ("Fruit", "Fridge", 10, "Ripen at room temperature, then refrigerate."),
    "peas": ("Vegetable", "Freezer", 180, "Freeze for long storage; use within 5 days if fresh."),
    "pineapple": ("Fruit", "Pantry", 3, "Keep whole at room temperature; refrigerate cut pieces."),
    "pomegranate": ("Fruit", "Fridge", 30, "Store whole in the fridge crisper."),
    "potato": ("Vegetable", "Pantry", 30, "Keep in a cool, dark place; away from onions."),
    "peppers": ("Vegetable", "Fridge", 7, "Store unwashed in a breathable bag in the crisper."),
    "raddish": ("Vegetable", "Fridge", 10, "Remove the greens and store in a sealed bag."),
    "soy beans": ("Legume", "Freezer", 180, "Freeze for long storage; use within 5 days if fresh."),
    "spinach": ("Vegetable", "Fridge", 5, "Keep dry in a breathable bag."),
    "strawberry": ("Fruit", "Fridge", 5, "Keep unwashed in a ventilated container; rinse just before eating."),
    "sweetcorn": ("Vegetable", "Freezer", 180, "Blanch and freeze for long storage; use within 7 days if fresh."),
    "sweetpotato": ("Vegetable", "Pantry", 21, "Keep in a cool, dark place; do not refrigerate."),
    "tomato": ("Vegetable", "Pantry", 7, "Ripen at room temperature; refrigerate once cut."),
    "turnip": ("Vegetable", "Fridge", 14, "Remove the greens and keep in the crisper."),
    "watermelon": ("Fruit", "Fridge", 7, "Keep whole in the fridge; refrigerate cut pieces promptly."),
    "yogurt": ("Dairy", "Fridge", 10, "Keep sealed and cold; use a clean spoon to avoid contamination."),
}


def suggestion_for(food: str, today: date | None = None) -> dict | None:
    """Return a storage suggestion for a recognised food name, or ``None``."""
    key = (food or "").strip().lower()
    entry = FOOD_STORAGE_GUIDE.get(key)
    if entry is None:
        return None
    category, location, days, tip = entry
    reference = today or date.today()
    return {
        "food": key,
        "category": category,
        "storage_location": location,
        "shelf_life_days": days,
        "suggested_expiry_date": (reference + timedelta(days=days)).isoformat(),
        "tip": tip,
        "disclaimer": "General estimate only. Check the food and its label before use.",
    }


def all_suggestions(today: date | None = None) -> dict[str, dict]:
    """Return suggestions for every trained food (used by the demo UI)."""
    return {key: suggestion_for(key, today) for key in FOOD_STORAGE_GUIDE}
