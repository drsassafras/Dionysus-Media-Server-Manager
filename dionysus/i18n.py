"""Translations.

Text the app makes on the server (health checks, the Activity report, the event log,
error messages, Home Assistant names) is written as an ``M`` message: a template with
its values kept apart, e.g. ``M("Pool {pool} is {pct}% full", pool="tank", pct=91)``.

* An ``M`` *is* a ``str`` (its English text), so logs, tests and string comparisons
  carry on working unchanged.
* Sent to the browser, it travels as ``{"_t": template, "_p": values}`` and each
  browser shows it in its own language (web/i18n.js does the same lookups as here).
* MQTT has no browser, so Home Assistant gets it rendered here, in the language
  chosen under Settings → MQTT.

Catalogs live in web/i18n/<code>.json, keyed by the English template:
``{"Pool {pool} is {pct}% full": "Le pool {pool} est plein à {pct} %"}``. A plural
has one entry per CLDR category: ``{"{n} files": {"one": "{n} Datei", "other": "{n} Dateien"}}``.

English is the original. The base text is Canadian English; en-US and en-GB only
override the spellings that differ (colour/color, analyze/analyse...: callboard's spellings rule
holds them, from en-CA). en-GB is Oxford spelling: -ize, as the Canadian original.

The other languages are a preview (PREVIEW): offered, but still in progress, so the language menu
lists them apart and a release doesn't wait for them (callboard.toml's [i18n] preview).
"""

import json
import os
import re
import threading
from collections.abc import Callable
from typing import Any

I18N_DIR = os.path.join(os.path.dirname(__file__), "web", "i18n")

# Code, name in its own language. English first: it's the original.
LANGUAGES = [
    ("en", "English (Canada)"), ("en-US", "English (US)"), ("en-GB", "English (UK)"),
    ("es", "Español"), ("fr", "Français"), ("de", "Deutsch"), ("pt-BR", "Português (Brasil)"),
    ("it", "Italiano"), ("nl", "Nederlands"), ("pl", "Polski"), ("ru", "Русский"),
    ("ja", "日本語"), ("zh-CN", "简体中文"), ("ko", "한국어"), ("zh-TW", "繁體中文"),
    ("tr", "Türkçe"), ("sv", "Svenska"), ("uk", "Українська"),
]
CODES = [c for c, _ in LANGUAGES]
# The languages offered as a preview: still in progress, partly translated. The same list is callboard.toml's [i18n]
# preview and i18n.js's PREVIEW (TranslationTests holds the three the same).
PREVIEW = ("es", "fr", "de", "pt-BR", "it", "nl", "pl", "ru", "ja", "zh-CN", "ko", "zh-TW", "tr", "sv", "uk")

_PLACEHOLDER = re.compile(r"\{(\w+)\}")

# The names a message may leave to stand: a placeholder it isn't given a value for is filled from here, as things are
# when the message is said. One today, {server}: the media servers something applies to, named — "Plex", "Jellyfin",
# "Plex and Audiobookshelf" — which is the ones set up here unless the message gives its own (App.server_names says
# them, once there's an app; Plex until then, and with none set up). So no text says "Plex" for what any server does:
# it says {server}, and reads right whichever is there. The page fills the same name the same way (i18n.js, standing).
STANDING: dict[str, Callable[[], object]] = {"server": lambda: "Plex"}


def stand(name: str, says: Callable[[], object]) -> None:
    """A standing name given what it says from now on (``says``: asked each time a message leaves the name to stand)."""
    STANDING[name] = says


class M(str):  # noqa: SLOT000 — each message keeps its template, plural and parameters on itself, which str's slots can't hold
    """A message to translate. Its ``str`` value is the English text.

    ``M("{n} files", n=3, one="{n} file")`` is a plural: ``one`` is the English
    singular, and ``n`` picks the form in each language.
    """

    tmpl: str
    one: str | None
    params: dict
    live: bool
    howto: dict | None   # an instruction in other software: which, and for what version (howto.say)

    def __new__(cls, tmpl: str = "", one: str | None = None, **params):
        """The message: its English text, with its template, singular and parameters kept to translate."""
        n = params.get("n")
        text = one if one is not None and plural_category("en", n) == "one" else tmpl
        self = super().__new__(cls, fill(text, params, "en"))
        self.tmpl, self.one, self.params, self.howto = tmpl, one, params, None
        # (a standing name it wasn't given — {server} — is read again each time it's said, not kept as it stood now)
        self.live = any(name in STANDING and name not in params for name in _PLACEHOLDER.findall(text))
        return self

    def __reduce__(self):  # copy / pickle keep the template
        """Copied or pickled as its template (and, for an instruction in other software, which one: howto.say)."""
        return (_rebuild, (self.tmpl, self.one, self.params, self.howto))

    def json(self) -> dict:
        """The message as JSON the page translates: its template and parameters."""
        out: dict = {"_t": self.tmpl}
        if self.params:
            out["_p"] = {k: jsonable(v) for k, v in self.params.items()}
        if self.one is not None:
            out["_one"] = self.one
        if self.howto:  # (an instruction in other software: the page says it for the version there — howto.py)
            out["_g"] = self.howto
        return out


def _rebuild(tmpl, one, params, howto=None):
    out = M(tmpl, one=one, **params)
    if howto:
        out.howto = howto
    return out


class Fixed(float):
    """A number shown with a fixed count of decimals: Fixed(2.0, 1) is "2.0" (or "2,0")."""

    places: int

    def __new__(cls, value: float, places: int = 1):
        """``value`` rounded to ``places`` decimals, shown with that many."""
        self = super().__new__(cls, round(value, places))
        self.places = places
        return self

    def __reduce__(self):
        """Copied or pickled with its places."""
        return (Fixed, (float(self), self.places))


def size_text(n: float) -> M:
    """An amount of data in the unit that suits it: "3.2 MB", "41 MB", "1.6 GB"."""
    for tmpl, unit in (("{n} TB", 1e12), ("{n} GB", 1e9), ("{n} MB", 1e6), ("{n} KB", 1e3)):
        if n >= unit:
            return M(tmpl, n=Fixed(n / unit, 1 if n < 10 * unit else 0))
    return M("{n} B", n=round(n))


def duration_text(sec: float) -> M:
    """A length of time in the unit that suits it: "180 ms", "2.4 s", "38 s", "4 min 10 s", "1 h 5 min"."""
    if sec < 1:
        return M("{n} ms", n=round(sec * 1000))
    if sec < 60:
        return M("{n} s", n=Fixed(sec, 1 if sec < 10 else 0))
    if sec < 3600:
        m, s = divmod(round(sec), 60)
        return M("{m} min {s} s", m=m, s=s) if s else M("{m} min", m=m)
    h, m = divmod(round(sec / 60), 60)
    return M("{h} h {m} min", h=h, m=m) if m else M("{h} h", h=h)


def msg(error: BaseException) -> str:
    """An exception's message, keeping it translatable when it was raised with an ``M``."""
    first = error.args[0] if len(error.args) == 1 else None
    return first if isinstance(first, M) else str(error)


def jsonable(v) -> Any:
    """``v`` with every ``M`` inside turned into its JSON form (for the browser)."""
    if isinstance(v, M):
        return v.json()
    if isinstance(v, dict):
        return {k: jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    return v


def from_json(v):
    """The other way: an ``{"_t": ...}`` read back from history.json becomes an ``M`` again."""
    if isinstance(v, dict) and isinstance(v.get("_t"), str):
        params = {k: from_json(x) for k, x in (v.get("_p") or {}).items()}
        return M(v["_t"], one=v.get("_one"), **params)
    return v


# ------------------------------------------------------------------ plurals
# Each language's CLDR plural categories (the Unicode CLDR's plural rules, as Intl.PluralRules has them:
# resolvedOptions().pluralCategories). TranslationTests holds this and plural_category to the browser's own.
# French, Spanish, Italian and Portuguese's "many" is only for exact millions ("1 million de fichiers").
PLURAL_FORMS = {
    "en": ["one", "other"], "de": ["one", "other"], "nl": ["one", "other"], "sv": ["one", "other"], "tr": ["one", "other"],
    "es": ["one", "many", "other"], "fr": ["one", "many", "other"], "it": ["one", "many", "other"], "pt": ["one", "many", "other"],
    "pl": ["one", "few", "many", "other"], "ru": ["one", "few", "many", "other"], "uk": ["one", "few", "many", "other"],
    "ja": ["other"], "ko": ["other"], "zh": ["other"],
}


def plural_forms(lang: str) -> list[str]:
    """The CLDR plural categories a language has (PLURAL_FORMS, by its base language): one and other where it isn't listed."""
    return PLURAL_FORMS.get(lang.split("-")[0], ["one", "other"])


def plural_category(lang: str, n) -> str:
    """CLDR plural category of ``n`` (the same answer Intl.PluralRules gives)."""
    if not isinstance(n, (int, float)) or isinstance(n, bool):
        return "other"
    whole = float(n).is_integer()
    i = int(abs(n))
    base = lang.split("-")[0]
    if base in ("ja", "zh", "ko"):
        return "other"
    if base in ("es", "fr", "it", "pt") and whole and i and i % 1000000 == 0:
        return "many"
    if base in ("fr", "pt"):
        return "one" if i in (0, 1) else "other"
    if base in ("ru", "uk"):
        if not whole:
            return "other"
        if i % 10 == 1 and i % 100 != 11:
            return "one"
        if 2 <= i % 10 <= 4 and not 12 <= i % 100 <= 14:
            return "few"
        return "many"
    if base == "pl":
        if not whole:
            return "other"
        if i == 1:
            return "one"
        if 2 <= i % 10 <= 4 and not 12 <= i % 100 <= 14:
            return "few"
        return "many"
    return "one" if whole and i == 1 else "other"


# ----------------------------------------------------------------- numbers
# (thousands separator, decimal separator), as each language writes them.
_NBSP = " "
_SEPARATORS = {
    "en": (",", "."), "ja": (",", "."), "zh": (",", "."), "ko": (",", "."),
    "fr": (" ", ","), "pl": (_NBSP, ","), "ru": (_NBSP, ","), "uk": (_NBSP, ","), "sv": (_NBSP, ","),
    "es": (".", ","), "de": (".", ","), "pt": (".", ","), "it": (".", ","), "nl": (".", ","), "tr": (".", ","),
}


def number(v, lang: str) -> str:
    """A number in a language's style: its group and decimal separators."""
    group, dec = _SEPARATORS.get(lang.split("-")[0], (",", "."))
    if isinstance(v, Fixed):
        text = f"{v:,.{v.places}f}"
    elif isinstance(v, float) and not v.is_integer():
        places = min(2, len(repr(v).split(".")[1])) if "." in repr(v) else 1
        text = f"{v:,.{places}f}"  # callers round first; this keeps the decimals they kept
    else:
        text = f"{int(v):,}"
    # Spanish and Polish leave four-digit numbers ungrouped (2000, not 2.000).
    if lang.split("-")[0] in ("es", "pl") and abs(v) < 10000:
        text = text.replace(",", "")
    return text.replace(",", "\0").replace(".", dec).replace("\0", group)


def fill(text: str, params: dict, lang: str) -> str:
    """A template's {params} filled in, each in the language's style — one it wasn't given, with its standing name
    (STANDING) where it has one, and left as it is where it hasn't."""
    def sub(m):
        if m.group(1) in params:
            return value(params[m.group(1)], lang)
        if m.group(1) in STANDING:
            return value(STANDING[m.group(1)](), lang)
        return m.group(0)
    return _PLACEHOLDER.sub(sub, text)


def value(v, lang: str) -> str:
    """A parameter's value as text in the language: a message translated, a number in its style."""
    if isinstance(v, M):
        return render(v, lang)
    if isinstance(v, bool) or v is None:
        return str(v)
    if isinstance(v, (int, float)):
        return number(v, lang)
    if isinstance(v, (list, tuple)):  # a list of names: "a, b, c"
        return ("、" if lang.split("-")[0] in ("ja", "zh") else ", ").join(value(x, lang) for x in v)
    return str(v)


# ---------------------------------------------------------------- catalogs
_catalogs: dict[str, dict] = {}
_lock = threading.Lock()


def _load(code: str) -> dict:
    with _lock:
        if code not in _catalogs:
            try:
                with open(os.path.join(I18N_DIR, code + ".json"), encoding="utf-8") as fh:
                    _catalogs[code] = json.load(fh)
            except (OSError, ValueError):
                _catalogs[code] = {}
        return _catalogs[code]


def chain(lang: str) -> list[dict]:
    """Catalogs to look in, most specific first: en-US -> [en-US]; zh-TW -> [zh-TW]."""
    if lang == "en" or lang not in CODES:
        return []
    return [_load(lang)]


def lookup(key: str, lang: str):
    """A message's translation in the language, or its fallbacks', else None."""
    for cat in chain(lang):
        if key in cat:
            return cat[key]
    return None


def render(m, lang: str = "en") -> str:
    """``m`` in ``lang``. Plain strings come back as they are."""
    if not isinstance(m, M):
        return "" if m is None else str(m)
    if lang == "en" or lang not in CODES:
        if getattr(m, "live", False):  # (a standing name in it: said as things are now)
            return fill(m.one if m.one is not None and plural_category("en", m.params.get("n")) == "one" else m.tmpl, m.params, "en")
        return str(m)
    entry = lookup(m.tmpl, lang)
    if m.one is not None:
        cat = plural_category(lang, m.params.get("n"))
        if isinstance(entry, dict) and (entry.get(cat) or entry.get("other")):
            text = entry.get(cat) or entry.get("other") or ""
        elif isinstance(entry, str):
            text = entry
        else:  # not translated yet: English
            text = m.one if plural_category("en", m.params.get("n")) == "one" else m.tmpl
    else:
        text = entry if isinstance(entry, str) else m.tmpl
    return fill(text, m.params, lang)


def tr(text: str, lang: str) -> str:
    """A fixed string (no values) in ``lang``."""
    return render(M(text), lang)


def join(items: list, word: str = "and"):
    """"A", "A and B", "A, B and C", with the joining word translated."""
    items = list(items)
    if len(items) < 2:
        return items[0] if items else ""
    if word == "or":
        return M("{list} or {last}", list=items[:-1], last=items[-1])
    return M("{list} and {last}", list=items[:-1], last=items[-1])
