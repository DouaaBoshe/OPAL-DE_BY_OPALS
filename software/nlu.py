"""Understands what a guest says in a restaurant - Syrian Arabic and English. No internet, no AI service.

    detect_lang(text)        -> "ar" | "en"
    parse_items(text, menu)  -> [(item, qty)]      "two burgers and a lemonade" / "بدي تنين شاورما وكاسة ليمون"
    intents(text)            -> {"yes", "no", "done", "menu", "price", "remove", "waiter", "bill", "more", ...}
    find_number(text)        -> first number said  ("we are three" -> 3, "نحنا تلاتة" -> 3, "شخصين" -> 2)
"""

import difflib
import re

AR_LETTERS = re.compile(r"[\u0621-\u064a]")
_TASHKEEL = re.compile(r"[\u064b-\u0652\u0670\u0640]")
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def detect_lang(text):
    return "ar" if AR_LETTERS.search(str(text or "")) else "en"


def norm(text):
    t = str(text or "").lower().replace("’", "'").translate(_AR_DIGITS)
    t = _TASHKEEL.sub("", t)
    t = re.sub("[إأآٱ]", "ا", t)
    t = t.replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي")
    t = re.sub(r"[^a-z0-9' \u0621-\u064a]+", " ", t)
    t = t.replace("'", "")
    t = re.sub(r"(?<=\d)(?=[a-z\u0621-\u064a])|(?<=[a-z\u0621-\u064a])(?=\d)", " ", t)
    return " ".join(t.split())


PLURALS = {"قهوات": "قهوه", "قهاوي": "قهوه", "شايات": "شاي", "كولات": "كولا", "بيتزات": "بيتزا", "كنافات": "كنافه"}


def tokens(text):
    return [PLURALS.get(t, t) for t in norm(text).split()]


_AR_PREFIX = ("وال", "بال", "فال", "لل", "ال", "و", "ب", "ف", "ل")
_AR_SUFFIX = ("تين", "ين", "ات", "ان")


def _is_ar(tok):
    return bool(AR_LETTERS.search(tok))


def variants(tok):
    """'burgers' -> ['burgers', 'burger'];  'والشاورما' -> [..., 'شاورما'];  'صحنين' -> [..., 'صحن']"""
    out = [tok]
    if _is_ar(tok):
        stems = [tok]
        for p in _AR_PREFIX:
            if tok.startswith(p) and len(tok) - len(p) >= 2:
                stems.append(tok[len(p):])
        for s in list(stems):
            for suf in _AR_SUFFIX:
                if s.endswith(suf) and len(s) - len(suf) >= 2:
                    stems.append(s[:-len(suf)])
                    if suf == "تين":
                        stems.append(s[:-3] + "ه")        # كاستين -> كاسه
        for s in stems:
            if s not in out:
                out.append(s)
        return out
    if len(tok) > 3 and tok.endswith("es"):
        out.append(tok[:-2])
    if len(tok) > 2 and tok.endswith("s"):
        out.append(tok[:-1])
    return out


def _is_dual(word, tok):
    """Arabic dual: صحن -> صحنين, كاسه -> كاستين, بيتزا -> بيتزاتين"""
    if not _is_ar(tok):
        return False
    for v in variants(tok)[:1] + [tok[len(p):] for p in _AR_PREFIX if tok.startswith(p)]:
        if v in (word + "ين", word + "تين", word[:-1] + "تين", word + "اتين"):
            return True
    return False


def _same(word, tok):
    for v in variants(tok):
        if v == word:
            return True
        if len(word) >= 5 and len(v) >= 4 and difflib.SequenceMatcher(None, word, v).ratio() >= 0.82:
            return True
    return False


# ------------------------------------------------------------------ numbers
NUMBER_WORDS = {
    "one": 1, "a": 1, "an": 1, "single": 1, "two": 2, "couple": 2, "pair": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "for": 4, "to": 2, "too": 2, "won": 1,
}
AR_NUMBER_WORDS = {
    "واحد": 1, "وحده": 1, "تنين": 2, "اتنين": 2, "ثنين": 2, "اثنين": 2, "اثنان": 2, "زوج": 2,
    "تلاته": 3, "ثلاثه": 3, "تلات": 3, "ثلاث": 3, "اربعه": 4, "اربع": 4, "خمسه": 5, "خمس": 5,
    "سته": 6, "سبعه": 7, "سبع": 7, "تمانيه": 8, "ثمانيه": 8, "تمان": 8, "ثمان": 8,
    "تسعه": 9, "تسع": 9, "عشره": 10, "عشر": 10, "شخصين": 2, "نفرين": 2, "صحنين": 2, "كاستين": 2, "فنجانين": 2, "قطعتين": 2, "علبتين": 2,
    "شخصان": 2, "اثنتان": 2, "اثنتين": 2, "ثلاثة اشخاص": 3, "واحده": 1, "شخص": 1,
}
NUMBER_WORDS.update({norm(k): v for k, v in AR_NUMBER_WORDS.items()})
WEAK_NUMBERS = {"a", "an", "for", "to", "too", "won"}   # only count right before a dish
ALONE_WORDS = {"alone", "myself", "only me", "just me", "لحالي", "وحدي", "انا بس", "بس انا", "انا وحدي", "شخص واحد"}


def number_at(tok):
    if tok.isdigit():
        n = int(tok)
        return n if 0 < n <= 50 else None
    if tok in NUMBER_WORDS:
        return NUMBER_WORDS[tok]
    if _is_ar(tok):
        for v in variants(tok)[1:]:
            if v in AR_NUMBER_WORDS and len(v) >= 3:
                return AR_NUMBER_WORDS[v]
    return None


def find_number(text):
    toks = tokens(text)
    joined = " ".join(toks)
    if any(norm(w) in joined for w in ALONE_WORDS):
        return 1
    for t in toks:
        if t in WEAK_NUMBERS:
            continue
        n = number_at(t)
        if n:
            return n
    return None


# ------------------------------------------------------------------ intents
INTENT_PHRASES = {
    "yes": [ "نعم", "أجل", "بالتأكيد", "حسنا", "موافقون", "أكد الطلب","yes", "yeah", "yep", "yup", "sure", "ok", "okay", "correct", "right", "confirm", "please do",
            "of course", "absolutely", "perfect", "great", "go ahead",
            "نعم", "اي", "ايه", "ايوه", "اكيد", "تمام", "ماشي", "اوكي", "صح", "طبعا", "اكد", "اكدلي", "مزبوط",
            "بالزبط", "موافق", "يلا"],
    "no": ["no", "nope", "not", "nah", "wrong", "لا", "لأ", "مو", "مش", "غلط", "لا لا"],
    "done": [ "هذا كل شيء", "هذا كل شي", "لا شيء آخر", "لا نريد شيئا", "انتهينا", "يكفي", "فقط هذا","thats all", "that is all", "thats it", "that is it", "nothing else", "done", "no thanks",
             "no thank you", "finished", "enough", "thank you", "thanks", "im good", "were good",
             "بس هيك", "هيك بس", "خلص", "خلصنا", "بكفي", "كفايه", "هاد كلشي", "هيك كلشي", "ما بدنا شي",
             "ما بدي شي", "شكرا", "هيك منيح", "كلشي"],
    "menu": [ "ماذا لديكم", "ماذا عندكم", "القائمه", "ما الموجود","menu", "what do you have", "what have you got", "options", "what do you serve", "what is there",
             "منيو", "المنيو", "قايمه", "شو عندكن", "شو عندكم", "شو في عندكن", "شو عندك", "شو في", "شو بتقدمو"],
    "price": [ "كم سعر", "كم ثمن", "ثمن", "كنسر", "كم السعر","how much", "price", "cost", "costs", "قديش", "بقديش", "بكم", "سعر", "حق", "كم حق", "شو حق"],
    "remove": [ "احذف", "ازل", "أزل", "لا نريد", "لا اريد", "الغ","remove", "cancel", "delete", "take off", "dont want", "do not want", "without",
               "شيل", "شيلي", "شيلو", "الغي", "لغي", "امسح", "ما بدي", "ما بدنا", "بلا", "بدون"],
    "waiter": [ "موظفا", "شخصا","waiter", "waitress", "staff", "someone", "a person", "human", "manager",
               "نادل", "جرسون", "كرسون", "موظف", "حدا", "المدير", "مدير", "كابتن"],
    "bill": [ "الفاتوره", "نريد ان ندفع","bill", "check", "pay", "receipt", "الحساب", "حساب", "فاتوره", "ادفع", "بدنا ندفع"],
    "more": [ "ايضا", "أيضا", "اضافي","more", "another", "extra", "كمان", "زياده"],
    "greet": [ "مرحبا بك", "اهلا وسهلا", "مساء الخير","hello", "hi", "hey", "good morning", "good evening", "good afternoon",
              "مرحبا", "اهلا", "هلا", "السلام عليكم", "مسا الخير", "صباح الخير", "مرحبتين"],
    "repeat": ["repeat", "say again", "pardon", "say that again", "عيد", "عيدي", "شو قلت", "ما سمعت", "ما فهمت"],
    "got_it": [ "شكرا لك", "استلمنا الطعام", "اخذنا","got it", "took it", "i have it", "i took", "received", "taken", "thank you", "thanks",
               "اخدنا", "اخدت", "استلمنا", "استلمت", "وصل", "شكرا", "تسلم", "يسلمو", "يعطيك العافيه"],
    "ready": [ "نحن جاهزون", "جاهزون", "جلسنا","ready", "were ready", "we are ready", "sat down", "seated", "go ahead",
              "جاهزين", "جاهز", "قعدنا", "تفضل", "يلا"],
    "english": ["english", "in english", "speak english", "انكليزي", "انجليزي"],
    "arabic": ["arabic", "in arabic", "عربي", "بالعربي"],
}
_INTENTS = {k: [norm(p) for p in v] for k, v in INTENT_PHRASES.items()}


def intents(text):
    toks = tokens(text)
    joined = " " + " ".join(toks) + " "
    words = set(toks)
    for t in toks:
        if _is_ar(t):
            words.update(variants(t)[:3])          # "وشكرا" -> "شكرا"
    found = set()
    for intent, phrases in _INTENTS.items():
        for p in phrases:
            if (" " in p and f" {p} " in joined) or (" " not in p and p in words):
                found.add(intent)
                break
    if "remove" in found and "no" in found and not ({"no", "لا"} & words):
        found.discard("no")            # "don't want" / "ما بدي" is remove, not a plain "no"
    return found


# ------------------------------------------------------------------ robot commands
_GO_WORDS = {norm(w) for w in ("روح", "روحي", "روحو", "اذهب", "اذهبي", "توجه", "انتقل", "امشي", "امش", "خود", "ارجع", "رجاع", "تعال", "تعا", "وصل", "go", "return", "drive", "move", "come")}
_STOP_WORDS = {norm(w) for w in ("وقف", "وقفي", "اوقف", "قف", "توقف", "ستوب", "stop", "halt")}
_ORDINALS = {norm(w): n for n, ws in {1: ("اولي", "الاولي", "اول", "الاول", "first"),
                                      2: ("تانيه", "التانيه", "ثانيه", "الثانيه", "تاني", "التاني", "second"),
                                      3: ("تالته", "التالته", "ثالثه", "الثالثه", "تالت", "التالت", "third")}.items()
             for w in ws}


def command(text):
    """'روح على الطاولة التانية' -> 'table2' ; 'go to the kitchen' -> 'kitchen' ; 'وقف' -> 'stop' ; else None.
    A destination only counts together with a "go" word, so ordering food never moves the robot."""
    toks = tokens(text)
    words = {v for t in toks for v in variants(t)}
    if words & _STOP_WORDS and len(toks) <= 3:
        return "stop"
    if not words & _GO_WORDS:
        return None
    if words & {norm(w) for w in ("طاوله", "عالطاوله", "عطاوله", "للطاوله", "لطاوله", "table")}:
        for t in toks:
            for v in variants(t):
                n = _ORDINALS.get(v) or number_at(v)
                if n and v not in WEAK_NUMBERS:
                    return f"table{n}"
        return None
    for key, names in (("kitchen", ("مطبخ", "المطبخ", "عالمطبخ", "للمطبخ", "kitchen")),
                       ("reception", ("استقبال", "الاستقبال", "عالاستقبال", "للاستقبال", "reception")),
                       ("center", ("نص", "النص", "عالنص", "مركز", "المركز", "center", "centre", "middle")),
                       ("follow", ("نادل", "النادل", "جرسون", "الجرسون", "وراي", "الحقني", "waiter"))):
        if words & {norm(w) for w in names}:
            return key
    return None


# ------------------------------------------------------------------ menu
CATEGORY_WORDS = {
    "Starters": ["starter", "starters", "appetizer", "appetizers", "soup", "salad",
                 "مقبلات", "مقبلات", "شوربه", "شوربات", "سلطه", "سلطات"],
    "Mains": ["main", "mains", "main course", "dinner", "lunch", "رييسي", "رييسيه", "وجبات", "اكل", "اكلات", "غدا", "عشا"],
    "Desserts": ["dessert", "desserts", "sweet", "sweets", "حلو", "حلويات", "تحليه"],
    "Drinks": ["drink", "drinks", "beverage", "beverages", "مشروبات", "مشروب", "شرب", "عصاير"],
}
CATEGORY_NAMES = {"Starters": "starters", "Mains": "main dishes", "Desserts": "desserts", "Drinks": "drinks"}
CATEGORY_NAMES_AR = {"Starters": "المقبّلات", "Mains": "الأطباق الرئيسية", "Desserts": "الحلويات", "Drinks": "المشروبات"}


def item_phrases(item):
    names = ([item.get("name") or "", item.get("name_ar") or ""]
             + re.split(r"[,،\n]", item.get("keywords") or ""))
    seen, out = set(), []
    for n in names:
        toks = tokens(n)
        if toks and tuple(toks) not in seen:
            seen.add(tuple(toks))
            out.append(toks)
    return out


def _mentions(toks, menu):
    """[(start, end, item, dual)] - longest phrase wins, exact beats fuzzy, each word used once."""
    candidates = []
    for item in menu:
        for ph in item_phrases(item):
            n = len(ph)
            for i in range(len(toks) - n + 1):
                if all(_same(ph[k], toks[i + k]) for k in range(n)):
                    exact = sum(ph[k] in variants(toks[i + k]) for k in range(n))
                    dual = any(_is_dual(ph[k], toks[i + k]) for k in range(n))
                    candidates.append((i, i + n, item, exact, dual))
    candidates.sort(key=lambda c: (-(c[1] - c[0]), -c[3], c[0]))
    used, picked = set(), []
    for s, e, item, _, dual in candidates:
        if any(k in used for k in range(s, e)):
            continue
        used.update(range(s, e))
        picked.append((s, e, item, dual))
    picked.sort(key=lambda c: c[0])
    return picked


def parse_items(text, menu):
    """'two burgers and a lemonade' -> [(burger, 2), (lemon mint, 1)];  'تنين شاورما وبيتزا' -> [(shawarma, 2), (pizza, 1)]"""
    toks = tokens(text)
    found = _mentions(toks, menu)
    if not found:
        return []
    in_item = {k for st, en, _, _ in found for k in range(st, en)}
    first_s, first_e = found[0][0], found[0][1]
    first_e += first_e < len(toks) and toks[first_e] == "عدد"
    num_before = any(number_at(t) and t not in WEAK_NUMBERS for t in toks[max(0, first_s - 2):first_s])
    after_mode = (not num_before and first_e < len(toks) and toks[first_e] not in WEAK_NUMBERS
                  and number_at(toks[first_e]) is not None)          # "burger two, tea one" / "شاورما تلاتة"
    def joined(t):                                                  # "وتنين كولا": the "and" ties the number to the NEXT dish
        return t.startswith("و") and number_at(t[1:]) is not None

    def after(e):                                                   # "كولا عدد اتنين" / "برغر واحد"
        e += e < len(toks) and toks[e] == "عدد"
        ok = e < len(toks) and e not in in_item and toks[e] not in WEAK_NUMBERS and not joined(toks[e])
        return e if ok and number_at(toks[e]) else None
    after_mode = after_mode and not joined(toks[first_e])
    used, result = set(), []
    for idx, (s, e, item, dual) in enumerate(found):
        qty = None
        if after_mode:
            j = after(e)
            if j is not None:
                qty = number_at(toks[j])
                used.add(j)
        if qty is None:
            prev_end = found[idx - 1][1] if idx else 0
            for j in (s - 1, s - 2, s - 3):                           # "two burgers", "تنين صحن شاورما"
                if j < prev_end or j < 0 or j in used or j in in_item:
                    continue
                if toks[j] in WEAK_NUMBERS and j != s - 1:
                    continue
                n = number_at(toks[j])
                if n:
                    qty = n
                    used.add(j)
                    break
            j = after(e)
            nxt = found[idx + 1][0] if idx + 1 < len(found) else None
            if qty is None and j is not None and j + 1 != nxt:      # "برغر واحد وتنين كولا": one belongs to the burger
                qty = number_at(toks[j])
                used.add(j)
        result.append((item, qty or (2 if dual else 1)))
    merged = {}
    for item, qty in result:
        key = item["id"]
        merged[key] = (item, merged[key][1] + qty) if key in merged else (item, qty)
    return list(merged.values())


def categories_in(text):
    toks = tokens(text)
    joined = " " + " ".join(toks) + " "
    words = {v for t in toks for v in variants(t)}
    return [cat for cat, ws in CATEGORY_WORDS.items()
            if any((" " in norm(w) and f" {norm(w)} " in joined) or norm(w) in words for w in ws)]


# ------------------------------------------------------------------ speaking
AR_SPOKEN = {2: "اثنان", 3: "ثلاثة", 4: "أربعة", 5: "خمسة", 6: "ستة", 7: "سبعة", 8: "ثمانية", 9: "تسعة", 10: "عشرة"}


def item_name(item, lang="en"):
    return (item.get("name_ar") or item["name"]) if lang == "ar" else item["name"]


def qty_phrase(qty, name, lang="en"):
    if lang == "ar":
        return name if qty == 1 else f"{'تنين' if qty == 2 else AR_SPOKEN.get(qty, qty)} {name}"
    if qty == 1:
        return f"an {name}" if name[:1].lower() in "aeiou" else f"a {name}"
    plural = name if name.endswith("s") or "&" in name else name + "s"
    return f"{qty} {plural}"


def price_words(value, currency_word="dollars", lang="en", currency_ar="دولار"):
    value = round(float(value), 2)
    whole, cents = int(value), int(round((value - int(value)) * 100))
    if lang == "ar":
        return f"{whole} {currency_ar}" + (f" و{cents} سنت" if cents else "")
    return f"{whole} {currency_word}" + (f" {cents}" if cents else "")


def join_words(parts, lang="en"):
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return "".join(parts)
    if lang == "ar":
        return "، ".join(parts[:-1]) + " و" + parts[-1]
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def menu_words(menu):
    """Words that help the speech recognizer (Whisper prompt): dish names in both languages."""
    words = []
    for m in menu:
        words.append(m["name"])
        if m.get("name_ar"):
            words.append(m["name_ar"])
    return words
