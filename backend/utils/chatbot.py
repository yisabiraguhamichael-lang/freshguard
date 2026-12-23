"""
FreshGuard-aware, Wikipedia-backed, translation-enabled food storage assistant.

Supported languages: English (en), French (fr), Kinyarwanda (rw), Swahili (sw).

The assistant greets the signed-in user by name, answers questions about how
FreshGuard works, and checks whether the user is asking about their own
inventory. Inventory answers are read live from the Django ORM, scoped to the
caller's devices, and formatted textually so the existing chat UI and history
need no schema change. General food-storage questions are translated to English,
enriched with a curated guide and a real Wikipedia summary when possible, then
translated back into the requested language. Network failures degrade gracefully
to the built-in guide instead of raising to the API caller.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import logging
import re

try:
    import wikipedia
except ImportError:  # pragma: no cover - requirements install this package.
    wikipedia = None

try:
    from deep_translator import GoogleTranslator
except ImportError:  # pragma: no cover - requirements install this package.
    GoogleTranslator = None

logger = logging.getLogger(__name__)

SUPPORTED_LANGUAGES = {
    "en": "English",
    "fr": "French",
    "rw": "Kinyarwanda",
    "sw": "Swahili",
}

WIKIPEDIA_USER_AGENT = "SmartFoodStorageAssistant/1.0 (educational project)"

if wikipedia is not None:  # pragma: no branch - imported in normal deployments.
    try:
        wikipedia.set_user_agent(WIKIPEDIA_USER_AGENT)
        wikipedia.set_lang("en")
    except Exception:  # pragma: no cover - older wikipedia releases differ.
        logger.warning("Could not configure the Wikipedia client.", exc_info=True)

KNOWN_FOODS = (
    "apple",
    "avocado",
    "banana",
    "beef",
    "beetroot",
    "bell pepper",
    "bread",
    "butter",
    "cabbage",
    "capsicum",
    "carrot",
    "cauliflower",
    "cheese",
    "chicken",
    "chilli pepper",
    "corn",
    "cucumber",
    "egg",
    "eggplant",
    "fish",
    "garlic",
    "ginger",
    "grapes",
    "jalepeno",
    "kiwi",
    "lemon",
    "lettuce",
    "mango",
    "milk",
    "onion",
    "orange",
    "paprika",
    "pear",
    "peas",
    "pineapple",
    "pomegranate",
    "potato",
    "raddish",
    "rice",
    "soy beans",
    "spinach",
    "sweetcorn",
    "sweetpotato",
    "tomato",
    "turnip",
    "watermelon",
    "yogurt",
)

STORAGE_GUIDES = {
    "apple": "Store apples in the crisper drawer of the fridge. They last about 4-6 weeks and should be kept away from leafy greens because they release ethylene.",
    "banana": "Keep bananas at room temperature until ripe, then refrigerate them. Refrigeration slows ripening but the peel may darken.",
    "beef": "Keep raw beef in the coldest part of the fridge and use it within 1-2 days, or freeze it for 3-6 months.",
    "bell pepper": "Refrigerate whole bell peppers unwashed in a perforated bag for 1-2 weeks. Wash them immediately before use.",
    "bread": "Bread stays fresh at room temperature for 2-3 days. For longer storage, slice and freeze it.",
    "butter": "Refrigerate butter in its original wrapper for up to 2 months. It can be frozen for longer storage.",
    "cabbage": "Keep cabbage tightly wrapped in the fridge crisper for 1-2 months. Keep it dry to prevent mould.",
    "carrot": "Remove carrot tops, keep the roots dry, and refrigerate them in a sealed container for 3-4 weeks.",
    "cauliflower": "Store unwashed cauliflower in a loosely perforated bag in the fridge and use it within 1-2 weeks.",
    "cheese": "Wrap cheese tightly and refrigerate it. Hard cheeses last 3-4 weeks after opening; soft cheeses should be eaten sooner.",
    "chicken": "Store raw chicken in the coldest part of the fridge and cook within 1-2 days, or freeze it safely.",
    "cucumber": "Refrigerate cucumbers in the crisper drawer and use them within one week. Excess cold can cause chilling injury, so avoid the coldest shelf.",
    "egg": "Keep eggs in their carton in the main fridge body, not the door, and use them by the printed date.",
    "eggplant": "Store eggplant in a cool place or the crisper and use it within 3-5 days. Do not wash it before storage.",
    "fish": "Keep fresh fish on ice in the coldest part of the fridge and cook it within 1-2 days.",
    "garlic": "Store garlic in a dry, ventilated place away from direct sunlight. Do not refrigerate whole bulbs for long periods.",
    "ginger": "Wrap fresh ginger and store it in the fridge crisper for 2-3 weeks. Freeze sliced ginger for longer storage.",
    "grapes": "Keep grapes unwashed in a ventilated container in the fridge and use them within 1-2 weeks.",
    "lettuce": "Wash and dry lettuce thoroughly, wrap it in a paper towel, and refrigerate it in a sealed bag for about one week.",
    "milk": "Keep milk in the main body of the fridge, not the door. Follow the printed date and use it within about 5-7 days after opening.",
    "onion": "Store onions in a cool, dark, well-ventilated place. Keep them away from potatoes and do not refrigerate cut onions for more than a few days.",
    "orange": "Refrigerate oranges for 2-4 weeks or keep them in a cool, ventilated place for about one week.",
    "pear": "Ripen pears at room temperature, then refrigerate them for up to one week.",
    "pineapple": "Keep a whole pineapple at room temperature for a few days, or refrigerate cut pieces in a sealed container for 3-4 days.",
    "potato": "Store potatoes in a cool, dark, ventilated place. Do not refrigerate them and keep them away from onions.",
    "rice": "Store dry rice in a sealed container in a cool, dry cupboard. Cooked rice should be refrigerated promptly and used within one day.",
    "spinach": "Keep spinach dry and refrigerated in a breathable bag and use it within 3-5 days.",
    "tomato": "Store tomatoes at room temperature until fully ripe, then refrigerate them and use within one week.",
    "yogurt": "Keep yogurt refrigerated at all times and consume it by the printed date, usually within 1-2 weeks after opening.",
}

GENERIC_GUIDE = (
    "Keep the fridge between 1 and 4 Celsius and the freezer at -18 Celsius or "
    "colder. Store raw meat below ready-to-eat food, keep containers sealed, "
    "and check expiry dates regularly."
)

# Curated answers for common questions that do not name a specific food. These
# prevent the assistant from returning an unrelated encyclopedia article when
# the user asks something like "What temperature should my fridge be?".
TOPIC_GUIDES: tuple[tuple[str, str], ...] = (
    (
        r"\b(?:not|never|shouldn'?t|should not|don'?t|do not)\b[^.?!]{0,40}"
        r"\b(?:fridges?|refrigerat(?:e|ed|es|ing|or|ors)?)\b",
        "Do not refrigerate whole potatoes, onions, garlic, winter squash, "
        "unripe bananas, unripe tomatoes or bread you plan to eat within a few "
        "days. Cold, damp conditions can change their texture and flavour. Store "
        "them in a cool, dark, ventilated place instead.",
    ),
    (
        r"\b(?:power (?:cut|outage|failure)|blackout|electricity (?:cut|failure))\b",
        "Keep fridge and freezer doors closed during a power cut. A closed fridge "
        "keeps food cold for about 4 hours; a full freezer holds temperature for "
        "about 48 hours (24 hours if half full). Discard perishables that have "
        "been above 4 Celsius for more than 2 hours.",
    ),
    (
        r"\b(?:freez(?:e|er|ers|ing)|frozen)\b",
        "Keep the freezer at -18 Celsius (0 Fahrenheit) or colder. Freeze food in "
        "small portions, label it with the date, and use it within the recommended "
        "storage time. A full freezer holds temperature better during a power cut.",
    ),
    (
        r"\b(?:defrost(?:ing|ed)?|thaw(?:ing|ed)?)\b",
        "Thaw frozen food in the fridge, in a microwave using the defrost setting, "
        "or under cold running water in a sealed bag. Never thaw meat, fish or "
        "poultry on the counter. Cook food thawed in a microwave immediately.",
    ),
    (
        r"\b(?:leftovers?|left over|cooked (?:food|rice|meat|chicken))\b",
        "Cool leftovers within 2 hours of cooking, then refrigerate them in "
        "shallow, covered containers. Eat them within 3-4 days and reheat only "
        "once until steaming hot throughout. If you are unsure, throw it out.",
    ),
    (
        r"\b(?:temps?|temperatures?|thermostats?|how cold|degrees?|"
        r"fridge setting|refrigerator setting)\b",
        "Set the fridge to 1-4 Celsius (34-40 Fahrenheit) and use a fridge "
        "thermometer. Keep the coldest shelf for raw meat and fish, store "
        "ready-to-eat food above it, and leave room for cold air to circulate.",
    ),
    (
        r"\b(?:vegetables?|veggies?|produce|salads?|greens?)\b",
        "Keep most vegetables in the crisper drawer, unwashed, in breathable bags "
        "or containers. Remove ties and damaged leaves, keep ethylene producers "
        "such as apples and bananas away from leafy greens, and wash produce just "
        "before eating.",
    ),
    (
        r"\b(?:clean(?:ing|ed|s)?|hygiene|saniti[sz](?:e|ed|ing|er|ers)|"
        r"wip(?:e|ed|es|ing))\b",
        "Wipe spills immediately and clean the fridge shelves with warm soapy "
        "water, then rinse and dry them. Clean the door seals regularly, keep raw "
        "meat and fish on the lowest shelf, and wash hands, knives and boards "
        "after handling raw animal products.",
    ),
    (
        r"\b(?:safely?|spoil(?:ed|s|age)?|mould(?:y)?|mold(?:y)?|smell(?:s|y)?|"
        r"expiry|expire[sd]?|use by|best before|contaminat(?:e|ed|es|ion|ing)?)\b",
        "Check dates and signs of spoilage: slimy texture, unusual colour, an off "
        "smell or mould. When in doubt, throw it out. Keep raw meat and fish "
        "separate from ready-to-eat food, and refrigerate promptly after shopping.",
    ),
)

PROTEIN_TERMS = ("meat", "fish", "chicken", "beef", "pork", "egg")


# ---------------------------------------------------------------------------
# Personalised greetings and FreshGuard product answers
# ---------------------------------------------------------------------------
# A leading greeting is detected before any translation or Wikipedia lookup so
# "hello" gets an instant, personal reply even when the knowledge service is
# offline. The rest of the message (if any) is still answered normally.

GREETING_RE = re.compile(
    r"^(?:hello|hi|hey|howdy|greetings|good\s+(?:morning|afternoon|evening))"
    r"\b(?:\s+there)?[!.,\s]*",
    re.IGNORECASE,
)

GREETING_GUIDE = (
    "I am the FreshGuard assistant. I can help you:\n"
    "• check food storage, shelf life and safety\n"
    "• see what is in your inventory and what is expiring soon\n"
    "• understand how FreshGuard scans food, tracks devices and reads sensors\n"
    "• answer questions about your account and how the app works\n\n"
    "What would you like to know?"
)

# Curated answers about the FreshGuard product itself. These are checked before
# general food guides so "How do I add food?" is answered with app instructions
# rather than a random encyclopedia article. Patterns stay specific enough not
# to shadow ordinary storage questions such as "Keep milk in the fridge".
FRESHGUARD_GUIDES: tuple[tuple[str, str], ...] = (
    (
        r"\b(?:what(?:'s| is)|who (?:are|is)|tell me about|about)\b"
        r"[^.?!]{0,40}\bfresh\s?guard\b|^\s*fresh\s?guard\s*\??$",
        "FreshGuard is a smart food-storage assistant. It connects smart fridge "
        "devices and sensors, uses a camera model to recognise food, tracks "
        "inventory and expiry dates, and answers questions about safe storage. "
        "You can use the chat, the Inventory page and the device dashboard from "
        "the web app.",
    ),
    (
        r"\b(?:what can (?:you|fresh\s?guard) do|what do you do|how can you help|"
        r"help me|what (?:features|services)|who are you|what is your name)\b",
        "I am the FreshGuard assistant. I can answer questions about food "
        "storage, check what is in your inventory and what is expiring, explain "
        "how FreshGuard scans and recognises food, and help with account or "
        "device questions. Ask me anything about FreshGuard or food safety.",
    ),
    (
        r"\b(?:how does (?:fresh\s?guard|it|this) work|how (?:do|can) i use "
        r"fresh\s?guard|getting started|how to use)\b",
        "FreshGuard works in three steps: (1) register a smart device and add "
        "food to your inventory with its location and expiry date, (2) scan "
        "food with the camera so the AI model recognises it, and (3) use chat "
        "or the dashboard to see stock, shelf life and safety advice. Sensors "
        "report fridge conditions and the app flags items close to expiry.",
    ),
    (
        r"\b(?:scan|scanner|camera|photo|image|detect(?:ion)?|"
        r"recogni[sz](?:e|er|ing|ation)|predict(?:ion)?|identif(?:y|ication)|"
        r"machine learning|ai|model|accuracy)\b",
        "FreshGuard uses a MobileNetV2 image model trained on 36 food classes "
        "at 128x128 pixels. A scan is labelled 'known' only when the top "
        "prediction is at least 95% confident and clearly ahead of the next "
        "choice; a close but weaker match is shown as 'best_match', and "
        "uncertain scans are 'unknown' so you can double-check them.",
    ),
    (
        r"\b(?:add|create|enter|upload|record)\b[^.?!]{0,30}"
        r"\b(?:food|item|product|inventory|stock)\b",
        "To add food, open the Inventory page, choose Add item, and enter the "
        "food name, category, quantity, storage location (fridge, freezer or "
        "pantry) and expiry date. Once saved you can ask me 'Show me the food "
        "I have in the fridge' and I will read it live from your account.",
    ),
    (
        r"\b(?:devices?|sensors?)\b|\b(?:register|connect|pair|set up)\b"
        r"[^.?!]{0,30}\b(?:device|fridge|freezer)\b",
        "FreshGuard links ESP32-based smart devices to your account. Each "
        "device reports sensor readings such as temperature, humidity and air "
        "quality, and its owner sees the items stored in it. An administrator "
        "can view every registered device; a customer sees only their own.",
    ),
    (
        r"\b(?:alert|notification|notify|reminder)\b",
        "FreshGuard highlights items that are expiring soon in the Inventory "
        "page and in chat — just ask 'What is expiring?' It uses expiry dates "
        "and sensor readings so you can act before food goes bad. In this demo "
        "the warning appears in the app rather than by email.",
    ),
    (
        r"\b(?:account|login|log in|password|reset password|sign up|"
        r"register account|role|admin|customer|system owner)\b",
        "FreshGuard has two roles: Customer, who manages their own devices and "
        "food, and System Owner (admin), who can view all devices, users and "
        "inventory. You can sign in with your username or email, and the demo "
        "login page includes a password-reset link. The demo reset is local; a "
        "production deployment should email a secure reset link.",
    ),
)


@dataclass(frozen=True)
class ChatbotResult:
    """Structured result returned by the chatbot engine."""

    answer: str
    source: str
    language: str
    query: str


def normalize_language(language: str | None) -> str:
    """Return a supported language code, defaulting to English."""
    code = (language or "en").strip().lower()[:2]
    return code if code in SUPPORTED_LANGUAGES else "en"


def sanitize_message(message: str) -> str:
    """Normalize whitespace and cap untrusted user input."""
    cleaned = re.sub(r"\s+", " ", (message or "")).strip()
    return cleaned[:500]


@lru_cache(maxsize=512)
def _cached_translate(text: str, source: str, target: str) -> str:
    """Translate text with an in-process cache to reduce provider calls."""
    if not text or source == target or GoogleTranslator is None:
        return text
    try:
        translated = GoogleTranslator(source=source, target=target).translate(text)
        return (translated or text).strip()
    except Exception:
        logger.warning(
            "Translation failed (%s -> %s); returning the source text.",
            source,
            target,
            exc_info=True,
        )
        return text


def translate_text(text: str, source: str, target: str) -> str:
    """Safe public translation wrapper with length protection."""
    if not text:
        return ""
    return _cached_translate(text[:4500], source, target)


def _greeting_name(user: Any) -> str:
    """Return the signed-in user's friendly name for a personal greeting."""
    if user is None:
        return ""
    name = getattr(user, "username", None) or getattr(user, "display_name", None)
    return str(name).strip() if name else ""


def _greeting_line(user: Any) -> str:
    """Build the personal welcome line shown at the start of a greeting."""
    name = _greeting_name(user)
    if name:
        return f"Welcome {name} as user."
    return "Welcome to FreshGuard."


def _split_greeting(message: str) -> tuple[str, str]:
    """Split a leading greeting from the rest of the message.

    Returns ``(greeting, remainder)``. When there is no leading greeting the
    first element is empty and the message is returned unchanged.
    """
    match = GREETING_RE.match(message)
    if not match:
        return "", message
    greeting = message[: match.end()].strip()
    remainder = message[match.end() :].strip(" \t\r\n.,!?")
    return greeting, remainder


def _greeting_answer(user: Any, language: str, query: str) -> ChatbotResult:
    """Return an instant personal greeting without touching external services."""
    answer = f"{_greeting_line(user)}\n\n{GREETING_GUIDE}"
    if language != "en":
        answer = translate_text(answer, "en", language)
    return ChatbotResult(
        answer=answer.strip(),
        source="FreshGuard assistant",
        language=language,
        query=query,
    )


def _prepend_greeting(result: ChatbotResult, prefix: str) -> ChatbotResult:
    """Return a result with a personal greeting placed before the answer."""
    if not prefix:
        return result
    return ChatbotResult(
        answer=prefix + result.answer,
        source=result.source,
        language=result.language,
        query=result.query,
    )


def _extract_freshguard_guide(question: str) -> str | None:
    """Return a curated answer for a FreshGuard product question."""
    normalized = question.lower()
    for pattern, guide in FRESHGUARD_GUIDES:
        if re.search(pattern, normalized):
            return guide
    return None


def _extract_food(question: str) -> str | None:
    """Find a known food name in a natural-language question."""
    normalized = question.lower()
    for food in sorted(KNOWN_FOODS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(food)}s?\b", normalized):
            return food
    return None


def _extract_topic(question: str) -> tuple[str, str] | None:
    """Return the first matching curated topic guide for a question."""
    normalized = question.lower()
    for pattern, guide in TOPIC_GUIDES:
        if re.search(pattern, normalized):
            return pattern, guide
    return None


def _strip_html(value: str) -> str:
    """Remove any markup returned by the Wikipedia client."""
    return re.sub(r"<[^>]+>", "", value or "").strip()


def _wikipedia_lookup(query: str, preferred_title: str | None = None) -> tuple[str, str] | None:
    """Return a title and concise summary from English Wikipedia."""
    if wikipedia is None or not query:
        return None

    candidate_titles: list[str] = []
    if preferred_title:
        candidate_titles.append(preferred_title)

    try:
        search_results = wikipedia.search(query, results=5)
        candidate_titles.extend(search_results)
    except Exception:
        logger.warning("Wikipedia search failed for %r.", query, exc_info=True)

    for title in dict.fromkeys(candidate_titles):
        try:
            summary = wikipedia.summary(title, sentences=3, auto_suggest=False)
            summary = re.sub(r"\s+", " ", _strip_html(summary)).strip()
            if summary:
                return title, summary
        except Exception:
            logger.info("Skipping unusable Wikipedia page %r.", title)
            continue
    return None


def _fallback_answer(question: str, food: str | None) -> str:
    """Compose a helpful answer when the external knowledge source is down."""
    if food and food in STORAGE_GUIDES:
        return STORAGE_GUIDES[food]
    topic = _extract_topic(question)
    if topic is not None:
        return topic[1]
    if any(term in question.lower() for term in PROTEIN_TERMS):
        return (
            "Keep raw meat, fish, poultry and eggs cold, separated from ready-to-eat "
            "foods, and follow their printed expiry dates. " + GENERIC_GUIDE
        )
    return (
        "I can help with shelf life, fridge and freezer temperatures, leftovers "
        "and food safety. A safe storage baseline: " + GENERIC_GUIDE
    )


# ---------------------------------------------------------------------------
# Live inventory answers
# ---------------------------------------------------------------------------
# Inventory phrasing is checked before Wikipedia and before the curated topic
# rules. Otherwise "show me vegetables I have" would be answered by the general
# vegetable guide and "show me apples I have" by an encyclopedia article.

INVENTORY_CUES = (
    "show me",
    "list my",
    "list the",
    "what do i have",
    "what food do i have",
    "which food do i have",
    "do i have",
    "my food",
    "my inventory",
    "my stock",
    "inventory",
    "categor",
    "expiring",
    "going bad",
    "stock",
    "montre",
    "j'ai",
    "ai-je",
    "catégories",
    "ibiryo",
    "chakula",
    "nina",
)

LOCATION_PATTERNS = {
    "Fridge": r"\b(?:fridges?|frigrators?|refrigerators?|iceboxes?|cold storage|frigo)\b",
    "Freezer": r"\b(?:freezers?|frozen)\b",
    "Pantry": r"\b(?:pantr(?:y|ies)|cupboards?|store cupboard)\b",
}

FRUIT_NAMES = (
    "apple", "avocado", "banana", "grapes", "kiwi", "lemon", "mango", "orange",
    "papaya", "pear", "pineapple", "pomegranate", "watermelon", "fruit",
)

VEGETABLE_NAMES = (
    "beetroot", "cabbage", "carrot", "cauliflower", "corn", "cucumber", "eggplant",
    "garlic", "ginger", "jalepeno", "lemon", "lettuce", "onion", "paprika", "peas",
    "potato", "raddish", "soy beans", "spinach", "sweetcorn", "sweetpotato",
    "tomato", "turnip", "vegetable", "veggie", "greens",
)

CATEGORY_TERMS = {
    "fruit": ("fruit",) + FRUIT_NAMES,
    "vegetable": ("vegetable", "veggie", "produce", "greens") + VEGETABLE_NAMES,
    "dairy": ("dairy", "milk", "cheese", "yogurt", "butter"),
    "meat": ("meat", "beef", "chicken", "pork", "fish", "egg"),
    "grain": ("grain", "rice", "bread", "cereal", "pasta"),
}

INVENTORY_TEXT = {
    "en": {
        "all": "You have {count} food items in your inventory:",
        "location": "You have {count} food items in the {location}:",
        "category": "You have {count} {category} items in your inventory:",
        "categories": "You have {count} food categories in your inventory:",
        "empty": "Your inventory is empty for this view. Add food items in the Inventory page and ask again.",
        "more": "...and {count} more item(s).",
        "fleet": "Administrator view: this covers all registered fridges.",
    },
    "fr": {
        "all": "Vous avez {count} aliments dans votre inventaire :",
        "location": "Vous avez {count} aliments dans le {location} :",
        "category": "Vous avez {count} aliments de catégorie {category} :",
        "categories": "Vous avez {count} catégories d'aliments :",
        "empty": "Votre inventaire est vide pour cette vue. Ajoutez des aliments puis redemandez.",
        "more": "...et {count} autre(s) élément(s).",
        "fleet": "Vue administrateur : cela couvre tous les réfrigérateurs.",
    },
    "rw": {
        "all": "Ufite ibiryo {count} muri inventari yawe:",
        "location": "Ufite ibiryo {count} muri {location}:",
        "category": "Ufite ibiryo {count} byo mu cyiciro {category}:",
        "categories": "Ufite ibyiciro {count} by'ibiryo:",
        "empty": "Nta biryo biri muri iyi nzira. Ongeramo ibiryo muri Inventory ugerageze again.",
        "more": "...n'ibindi {count}.",
        "fleet": "Kubayobozi: ibi birakubwira ibiri muri frigo zose.",
    },
    "sw": {
        "all": "Una vyakula {count} kwenye orodha yako:",
        "location": "Una vyakula {count} kwenye {location}:",
        "category": "Una vyakula {count} vya kikundi {category}:",
        "categories": "Una vikundi {count} vya vyakula:",
        "empty": "Hakuna vyakula kwenye mtazamo huu. Ongeza vyakula kwenye Inventory kisha uliza tena.",
        "more": "...na vitu vingine {count}.",
        "fleet": "Mwonekano wa msimamizi: hii inajumuisha friji zote.",
    },
}


def _detect_inventory_intent(question: str) -> dict[str, Any] | None:
    """Return a compact intent description when the user asks about their data."""
    normalized = question.lower()
    if not any(cue in normalized for cue in INVENTORY_CUES):
        return None

    intent: dict[str, Any] = {"scope": "list", "location": None, "category": None, "terms": ()}
    if re.search(r"\bcategor", normalized):
        intent["scope"] = "categories"
    elif re.search(r"\b(?:expiring|going bad|near expiry|use soon)", normalized):
        intent["scope"] = "expiring"

    for location, pattern in LOCATION_PATTERNS.items():
        if re.search(pattern, normalized):
            intent["location"] = location
            break

    for category, terms in CATEGORY_TERMS.items():
        if re.search(rf"\b{re.escape(terms[0])}s?\b", normalized):
            intent["category"] = category
            intent["terms"] = terms
            break

    food = _extract_food(normalized)
    if food and intent["scope"] != "categories":
        intent["terms"] = intent["terms"] or (food,)
    return intent


def _inventory_answer(
    intent: dict[str, Any], user: Any, language: str, query: str
) -> ChatbotResult:
    """Build a real, tenant-scoped answer from the current Django database."""
    from datetime import timedelta

    from django.apps import apps
    from django.db.models import Q
    from django.utils import timezone

    from users.permissions import is_admin_user

    FoodItem = apps.get_model("core", "FoodItem")
    queryset = FoodItem.objects.select_related("device", "device__owner")
    admin = is_admin_user(user)
    if not admin:
        queryset = queryset.filter(
            Q(device__owner=user) | Q(device__isnull=True, added_by=user)
        )

    location = intent.get("location")
    if location:
        queryset = queryset.filter(storage_location__iexact=location)

    terms = tuple(intent.get("terms") or ())
    if terms:
        condition = Q()
        for term in terms:
            condition |= Q(category__icontains=term) | Q(name__icontains=term)
        queryset = queryset.filter(condition)

    if intent.get("scope") == "expiring":
        limit = timezone.localdate() + timedelta(days=3)
        queryset = queryset.filter(expiry_date__lte=limit)

    queryset = queryset.distinct()
    text = INVENTORY_TEXT[language]
    scope = intent.get("scope")
    header: str

    if scope == "categories":
        categories = sorted(
            {(item.category or "Uncategorized").strip() for item in queryset},
            key=str.casefold,
        )
        if not categories:
            answer = text["empty"]
        else:
            header = text["categories"].format(count=len(categories))
            answer = "\n".join([header] + [f"• {name}" for name in categories])
    else:
        total = queryset.count()
        if total == 0:
            answer = text["empty"]
        else:
            if location:
                header = text["location"].format(count=total, location=location)
            elif intent.get("category"):
                header = text["category"].format(count=total, category=intent["category"])
            else:
                header = text["all"].format(count=total)
            lines = [header]
            for item in queryset[:50]:
                status = item.freshness_status.replace("_", " ")
                lines.append(
                    f"• {item.name} — qty {item.quantity} — {item.category} — "
                    f"{item.storage_location} — expires {item.expiry_date.isoformat()} "
                    f"({status})"
                )
            if total > 50:
                lines.append(text["more"].format(count=total - 50))
            answer = "\n".join(lines)

    if admin:
        answer += "\n" + text["fleet"]

    return ChatbotResult(
        answer=answer.strip(),
        source="Live inventory",
        language=language,
        query=query,
    )


def answer_question(message: str, language: str = "en", user: Any = None) -> ChatbotResult:
    """
    Answer a greeting, a FreshGuard product question, or a food-storage and
    inventory question.

    A signed-in user is greeted by name, and questions about FreshGuard itself
    are answered from a curated product guide before any Wikipedia lookup. When
    ``user`` is supplied, inventory questions are answered from the Django
    database first. General food questions still use Wikipedia plus a curated
    safety guide, and only query Wikipedia when a recognised food is named.

    Raises only for a blank message; all external failures are converted into a
    useful offline answer so the chat endpoint remains available.
    """
    language = normalize_language(language)
    cleaned = sanitize_message(message)
    if not cleaned:
        raise ValueError("A chat message is required.")

    greeting, remainder = _split_greeting(cleaned)
    if greeting and not remainder:
        return _greeting_answer(user, language, query=greeting)

    prefix = f"{_greeting_line(user)}\n\n" if greeting else ""

    # Product questions take priority over inventory lookups so "How do I add
    # food to my inventory?" gets instructions instead of a stock listing.
    freshguard_guide = _extract_freshguard_guide(remainder)

    if freshguard_guide is None and user is not None:
        direct_intent = _detect_inventory_intent(remainder)
        if direct_intent is not None:
            return _prepend_greeting(
                _inventory_answer(direct_intent, user, language, remainder), prefix
            )

    english_question = translate_text(remainder, "auto", "en")

    if freshguard_guide is None:
        freshguard_guide = _extract_freshguard_guide(english_question)

    if freshguard_guide is None and user is not None:
        translated_intent = _detect_inventory_intent(english_question)
        if translated_intent is not None:
            return _prepend_greeting(
                _inventory_answer(translated_intent, user, language, english_question),
                prefix,
            )

    if freshguard_guide is not None:
        base_answer = freshguard_guide
        source = "FreshGuard guide"
        search_query = english_question
    else:
        food = _extract_food(english_question)
        topic = _extract_topic(english_question)
        search_query = f"{food} food storage" if food else english_question

        wikipedia_result = (
            _wikipedia_lookup(search_query, preferred_title=food) if food else None
        )
        guide = STORAGE_GUIDES.get(food) if food else None

        if guide:
            if wikipedia_result:
                title, summary = wikipedia_result
                base_answer = f"{guide}\n\nMore context from Wikipedia:\n{summary}"
                source = f"Wikipedia: {title}"
            else:
                base_answer = guide
                source = "Built-in food storage guide"
        elif topic is not None:
            base_answer = topic[1]
            source = "Built-in food storage guide"
        elif wikipedia_result:
            title, summary = wikipedia_result
            base_answer = summary
            source = f"Wikipedia: {title}"
        else:
            base_answer = _fallback_answer(english_question, food)
            source = "Built-in food storage guide"

    combined = prefix + base_answer
    if language != "en":
        combined = translate_text(combined, "en", language)

    return ChatbotResult(
        answer=combined.strip(),
        source=source,
        language=language,
        query=search_query,
    )
