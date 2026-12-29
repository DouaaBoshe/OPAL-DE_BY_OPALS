"""The robot's brain: talking with guests (Syrian Arabic + English) and a priority queue of jobs.

Day in the life
  The robot lives at RECEPTION. When the camera sees a person there it says hello, asks how many they
  are, walks them to a free table (always through the center point), lets them sit, takes the order,
  sends it to the kitchen and goes back to reception.
  When the kitchen calls it, it drives to the kitchen, waits until the staff put the food on and press
  "Go", brings the food to the table, waits until the guests take it, then goes back to reception.

Job queue (lower number = first)
  0  kitchen  - the kitchen called the robot (pick up food -> deliver to a table)
  1  guest    - somebody is waiting at reception
  A job that has started is never interrupted (except STOP). If a guest and the kitchen are both
  waiting, the kitchen goes first and the robot tells the guests it will be right back.

Language
  The robot answers in the language the guest just spoke (Whisper tells us: ar / en).
  The default for greetings and the kitchen is VOICE_DEFAULT_LANG (Arabic).

States
  off · home (driving to reception) · wait (at reception)
  guest job  : ask_party · guiding · settling · take_order · confirm
  kitchen job: to_kitchen · at_kitchen · delivering · serving
"""

import itertools
import random
import re
import threading
import time
from collections import OrderedDict, deque
from datetime import datetime

import nlu

STATE_LABEL = {
    "en": {"off": "Off", "command": "Following your command", "home": "Going back to reception", "wait": "At reception - waiting for guests",
           "ask_party": "Asking how many guests", "guiding": "Walking guests to their table",
           "settling": "At the table - guests are sitting down", "take_order": "Taking the order",
           "confirm": "Confirming the order", "to_kitchen": "Going to the kitchen",
           "at_kitchen": "At the kitchen - waiting for the food", "delivering": "Bringing the food",
           "serving": "At the table - giving the food"},
    "ar": {"off": "متوقف", "command": "ينفذ الأمر", "home": "عائد إلى الاستقبال", "wait": "في الاستقبال - بانتظار الضيوف",
           "ask_party": "يسأل عن عدد الضيوف", "guiding": "يوصل الضيوف إلى الطاولة",
           "settling": "عند الطاولة - الضيوف يجلسون", "take_order": "يأخذ الطلب",
           "confirm": "يؤكد الطلب", "to_kitchen": "متجه إلى المطبخ",
           "at_kitchen": "في المطبخ - بانتظار الطعام", "delivering": "يوصل الطعام",
           "serving": "عند الطاولة - يسلّم الطعام"},
}
GUEST_STATES = ("ask_party", "guiding", "settling", "take_order", "confirm")
KITCHEN_STATES = ("to_kitchen", "at_kitchen", "delivering", "serving")
TRAVEL_STATES = ("home", "guiding", "to_kitchen", "delivering", "command")

TEXT = {
    "en": {
        "cmd_go": "Sure, I'm going to {place}.",
        "cmd_there": "I have arrived at {place}.",
        "cmd_lost": "Sorry, I couldn't find {place}.",
        "cmd_stop": "OK, I stopped.",
        "cmd_follow": "Sure, I'm following you.",
        "cmd_center": "Sure, going back to the center.",
        "cmd_blind": "Sorry, I can't move. My camera is not working.",
        "cmd_unknown": "I don't know that place.",
        "greet": "{hello} and welcome! How many people are you?",
        "closed": "{hello}! Sorry, we are closed now. We open at {open}. See you soon!",
        "party_again": "Sorry, I didn't catch that. How many people? For example: two, or three.",
        "full": "Welcome! Sorry, all tables are busy right now. A member of staff will help you in a moment.",
        "guide_drive": "Welcome! Your table is number {table}. Please follow me.",
        "guide_static": "Welcome! Your table is number {table}. Please go ahead.",
        "arrived": "Here we are! ",
        "at_table": "{first}This is table {table}. What would you like to order? For example: {examples}.",
        "settle": "Here we are, this is table {table}! Please have a seat. When you are settled, just tell me and I'll take your order.",
        "ready": "Great! What would you like to order? For example: {examples}.",
        "guiding_wait": "One moment please, I'm taking you to your table.",
        "bill": "Sure, the bill is on its way. Would you like anything else?",
        "price_item": "{name} is {price}",
        "price": "{items}. Would you like to order?",
        "removed": "OK, I removed {items}. Anything else?",
        "not_in_cart": "That's not in your order. What would you like?",
        "nothing_yet": "You haven't ordered anything yet. What would you like?",
        "hello_again": "Hello! What would you like to order?",
        "not_understood2": "Sorry, I didn't understand. Please say the dish name, or order on the screen.",
        "not_found": "Sorry, I couldn't find that on the menu. ",
        "added": "OK, I added {items}.",
        "sold_out": "Sorry, {items} is not available today.",
        "alt": "We have {items} instead.",
        "anything_else": "Anything else?",
        "cart": "Your order: {items}. The total is {total}.",
        "confirm": "{cart} Shall I confirm the order?",
        "order_fail": "Sorry, there was a problem sending the order. Could you repeat?",
        "placed": "Done! Your order number {id} is in the kitchen. I'll bring it to you as soon as it's ready. Enjoy!",
        "change": "OK, what would you like to change or add?",
        "confirm_again": "Shall I confirm the order? Please say yes or no.",
        "waiter": "Sure, a waiter is coming to you.",
        "menu_lead": "We have ",
        "menu_tail": ". What would you like to order?",
        "menu_short": "We have for example {items}. What would you like?",
        "menu_overview": "We have {cats}. Our main dishes are {mains}. Ask me about desserts or drinks, or tell me what you'd like.",
        "ask": "What would you like to order?",
        "example": "two burgers and a lemonade",
        "example_fmt": "two {main}s and a {drink}",
        "kitchen_hello": "Hello kitchen! I'm here. Put the food on me and press Go.",
        "kitchen_hello_table": "Hello kitchen! I'm here to take the order for table {table}.",
        "be_right_back": "Welcome! I'll be right with you, one moment please.",
        "serve": "Your order is here! Please take it from the tray. Enjoy your meal!",
        "serve_done": "Enjoy your meal! Call me if you need anything.",
        "serve_wait": "Please take your food from the tray, and tell me thank you when you're done.",
        "ai_fail": "Sorry, I'm not sure about that. A staff member will help you.",
        "confirm_follow": "Shall I confirm the order?",
        "party_follow": "How many people are you?",
        "lang_switch": "Sure, let's speak English. ",
    },
    "ar": {                              # Syrian. A list = several ways to say it, never the same one twice in a row
        "cmd_go": ["على عيني، رايح على {place}.", "تكرم عينك، طيران لعند {place}.", "شغّلت العجلات، وجهتي {place}."],
        "cmd_there": ["وصلنا على {place}، الحمد لله عالسلامة.", "هي {place}، ولا أحلى صفّة.", "تا داا! {place}."],
        "cmd_lost": ["والله ضيّعت {place}، كأنو لابس طاقية الإخفا.", "دوّرت على {place} وما لقيته، رح خبّر الشباب."],
        "cmd_stop": ["تمام.", "ولا حركة."],
        "cmd_follow": ["ماشي وراك، بس لا تركض كتير.", "أنا ظلّك."],
        "cmd_center": "راجع على بيتي بنص المطعم.",
        "cmd_blind": "عيوني مسكّرة، الكاميرا مو شغالة، فما بقدر امشي.",
        "cmd_unknown": "هالمكان مو عالخريطة تبعي.",
        "greet": ["{hello}! نوّرتوا المكان. كم شخص أنتو؟", "يا هلا يا هلا! قديش عددكم لنقّيلكم أحلى طاولة؟", "{hello}! شرّفتونا. كم كرسي بدنا؟"],
        "closed": "{hello}! للأسف مسكّرين هلأ، منفتح {open}. ناطرينكم!",
        "party_again": ["ما سمعت منيح، كم واحد أنتو؟", "الضجة أكلت الرقم، كم شخص؟"],
        "full": "يا أهلا! كل الطاولات مليانة هلأ، رح خبّر الشباب يدبروا الموضوع.",
        "guide_drive": ["طاولتكم رقم {table}، الحقوني!", "طاولة {table} عم تناديكم، تفضلوا معي."],
        "guide_static": "طاولتكم رقم {table}، تفضلوا.",
        "arrived": "وصلنا! ",
        "at_table": "{first}هي طاولة {table}. شو مشتهين؟ مثلاً {examples}.",
        "settle": ["هي طاولتكم، رقم {table}. ارتاحوا، ولما تقرروا احكولي.", "وصلنا على طاولة {table}! خدوا راحتكم وعيطولي بس تجهزوا."],
        "ready": ["يلا، شو مشتهين؟ مثلاً {examples}.", "اتفضلوا اطلبوا واتمنوا! مثلاً {examples}."],
        "guiding_wait": "لحظة، وصلنا تقريباً.",
        "bill": "من عيوني، الفاتورة جاية. بدكم شي تاني؟",
        "price_item": "{name} بـ{price}",
        "price": "{items}. منزّلكم ياها؟",
        "removed": "شلنا {items}. شي تاني؟",
        "not_in_cart": "هاد أصلاً مو بالطلب. شو بدكم؟",
        "nothing_yet": "لسا ما طلبتوا شي! شو مشتهين؟",
        "hello_again": ["أهلين وسهلين! شو بحطلكم؟", "يا هلا! شو نفسكم فيه؟"],
        "not_understood2": "ما لقطتها. قولوا اسم الأكلة أو نقّوا من الشاشة.",
        "not_found": ["هي مو عنا، بس عنا أطيب. ", "ما لقيتها بالمنيو. "],
        "added": ["تمام، {items}.", "اختيار بيفهم! {items}.", "سجّلت {items}."],
        "sold_out": "{items} خلص اليوم، الناس ما قصّرت.",
        "alt": "بس في {items}، ما بتندموا.",
        "anything_else": ["شي تاني؟", "شو كمان؟", "منزيد شي عالطاولة؟"],
        "cart": "طلبكم {items}، المجموع {total}.",
        "confirm": ["{cart} نبعته عالمطبخ؟", "{cart} تمام هيك؟"],
        "order_fail": "صار خلل صغير وما انبعت الطلب. بتعيدولي ياه؟",
        "placed": ["طار الطلب عالمطبخ، رقمه {id}. صحتين سلف!", "تم! طلب رقم {id} صار عند الشيف. بجيبه لعندكم أول ما يجهز."],
        "change": "ولا يهمكم، شو منغيّر أو منزيد؟",
        "confirm_again": "نأكّد الطلب؟ قولوا إي أو لأ.",
        "waiter": "هلأ بيجي حدا من الشباب لعندكم.",
        "menu_lead": "عنا ",
        "menu_tail": ". شو بتنقّوا؟",
        "menu_short": "عنا مثلاً {items}. شو بتنقّوا؟",
        "menu_overview": "عنا {cats}. ومن الأطباق الأساسية {mains}. اسألوني عن الحلو والمشروبات كمان.",
        "ask": ["شو مشتهين؟", "شو بحطلكم؟"],
        "example": "تنين شاورما وكاسة عصير برتقال",
        "example_fmt": "تنين {main} و{drink}",
        "kitchen_hello": ["شيف! أنا هون، حط الأكل عالصينية واضغط انطلق.", "ريحة المطبخ بتشحن البطارية! حطوا الأكل واضغطوا انطلق."],
        "kitchen_hello_table": ["شيف! جيت آخد طلب طاولة {table}.", "طلب طاولة {table} لو سمحت يا فنان."],
        "be_right_back": "يا أهلا! دقيقة وبكون عندكم.",
        "serve": ["إجا الأكل! خدوه من الصينية، وصحتين.", "سخن من المطبخ لعندكم! تفضلوا من الصينية، وصحتين وعافية."],
        "serve_done": ["صحتين وعافية! إذا لزمكم شي عيطولي.", "بالهنا والشفا!"],
        "serve_wait": "خدوا الصحون من عالصينية، وبس تخلصوا قولولي شكراً.",
        "ai_fail": ["هي فوق طاقة بطاريتي، بسأل حدا من الشباب.", "والله ما بعرفها، بس بعرف مين بيعرف."],
        "confirm_follow": "نأكّد الطلب؟",
        "party_follow": "كم شخص أنتو؟",
        "lang_switch": "تكرم، منحكي عربي. ",
    },
}


class VoiceAgent:
    def __init__(self, cfg, get_menu, place_order, navigator, camera, publish, notify, ai=None, info_path=None,
                 mark_served=None):
        self.cfg = cfg
        self.get_menu = get_menu          # () -> list of menu dicts
        self.place_order = place_order    # (table, [(item_id, qty)], note) -> order dict
        self.mark_served = mark_served    # (order_id) -> None
        self.navigator = navigator
        self.camera = camera
        self.publish = publish            # (event_type, data)
        self.notify = notify              # (text) -> message to the admin/kitchen
        self.currency = getattr(cfg, "CURRENCY_WORD", "dollars")
        self.currency_ar = getattr(cfg, "CURRENCY_WORD_AR", "دولار")
        self.idle_reset = getattr(cfg, "IDLE_RESET_S", 120)
        self.serve_wait = getattr(cfg, "SERVE_WAIT_S", 45)
        self.default_lang = getattr(cfg, "VOICE_DEFAULT_LANG", "ar")
        self.tables = list(range(1, cfg.TABLES + 1))

        self._last_said, self._told = {}, set()
        self.state = "off"
        self.on_lang = None               # set by the server: tell the microphone which language to expect
        self.lang = self.default_lang
        self.table = None
        self.party = None
        self.cart = OrderedDict()         # item id -> qty
        self.last_item = None
        self.fails = 0
        self.busy = set()
        self.table_lang = {}              # table -> language the guests spoke (for serving the food)
        self.where = "reception"          # where the robot is (reception / kitchen / table N / ...)
        self.log = deque(maxlen=80)
        self.ai = ai
        self.info_path = info_path
        self.history = deque(maxlen=8)
        self.thinking = False
        self._conv = 0
        self.on_say = None                # set by the server: (text, lang) -> make the voice + mute the mic

        # job queue
        self.queue = []                   # [{id, kind, prio, at, table, order_id, label}]
        self.job = None
        self._ids = itertools.count(1)
        self._last_guest_done = 0.0

        self._lock = threading.RLock()
        self._step_started = time.time()
        self._last_activity = time.time()
        threading.Thread(target=self._watchdog, daemon=True).start()

    # ------------------------------------------------------------ language
    @property
    def lang(self):
        return self._lang

    @lang.setter
    def lang(self, value):
        self._lang = value
        if self.on_lang:
            try:
                self.on_lang(value)
            except Exception:
                pass

    def t(self, key, **kw):
        text = TEXT[self.lang][key]
        if isinstance(text, list):                      # never the same sentence twice in a row
            text = random.choice([x for x in text if x != self._last_said.get(key)] or text)
            self._last_said[key] = text
        return text.format(**kw)

    def _set_lang(self, lang):
        if lang in TEXT and lang != self.lang:
            self.lang = lang
            return True
        return False

    @staticmethod
    def _minutes(hhmm):
        h, m = (int(x) for x in str(hhmm).split(":"))
        return h * 60 + m

    def is_open(self, now=None):
        now = now or datetime.now()
        o = self._minutes(getattr(self.cfg, "OPEN_TIME", "10:00"))
        c = self._minutes(getattr(self.cfg, "CLOSE_TIME", "00:00"))
        m = now.hour * 60 + now.minute
        if o == c:
            return True
        return o <= m < c if o < c else (m >= o or m < c)       # closing after midnight

    def hello(self):
        h = datetime.now().hour
        if self.lang == "ar":
            return "صباح الخير" if 5 <= h < 12 else "مسا الخير" if h >= 16 else "يا هلا"
        return "Good morning" if 5 <= h < 12 else "Good afternoon" if h < 17 else "Good evening"

    def _open_time_words(self):
        h, m = (int(x) for x in getattr(self.cfg, "OPEN_TIME", "10:00").split(":"))
        if self.lang == "ar":
            part = "صباحاً" if h < 12 else "ظهراً" if h < 16 else "مساءً"
            return f"الساعة {h % 12 or 12}{' و' + str(m) + ' دقيقة' if m else ''} {part}"
        return f"{h % 12 or 12}{':%02d' % m if m else ''} {'AM' if h < 12 else 'PM'}"

    def _name(self, item):
        return nlu.item_name(item, self.lang)

    def _price(self, value):
        return nlu.price_words(value, self.currency, self.lang, self.currency_ar)

    def _join(self, parts):
        return nlu.join_words(parts, self.lang)

    # ------------------------------------------------------------ AI (free conversation)
    def _system_prompt(self):
        try:
            with open(self.info_path, encoding="utf-8") as f:
                info = "\n".join(l for l in f.read().splitlines() if l.strip() and not l.startswith("#"))
        except (OSError, TypeError):
            info = ""
        menu = "\n".join(f"- {m['name']} / {m.get('name_ar') or m['name']} ({m['category']}): "
                         f"{m['price']:.2f} {self.currency}" + ("" if m.get("available", 1) else " - SOLD OUT today")
                         for m in self.get_menu())
        menu_ids = {m["id"]: m for m in self.get_menu()}
        cart = ", ".join(f"{q} x {self._name(menu_ids[i])}" for i, q in self.cart.items() if i in menu_ids) or "nothing yet"
        now = datetime.now()
        if self.lang == "ar":
            style = "Answer ONLY in simple, polite Modern Standard Arabic (الفصحى). Never answer in English."
        else:
            style = "Answer in English."
        return (
            "You are Opalide, a friendly waiter robot in a restaurant. You talk out loud with guests.\n"
            f"Now it is {now:%A %H:%M}. The restaurant is {'open' if self.is_open() else 'closed'}.\n"
            f"Guest table: {self.table or 'not seated yet'}. Their order so far: {cart}.\n\n"
            f"RESTAURANT INFORMATION:\n{info}\n\nMENU (the only dishes and prices, English / Arabic name):\n{menu}\n\n"
            f"RULES: {style} 1 or 2 short, warm sentences, like speaking (no lists, no emojis, no markdown). "
            "Only use the information and menu above - never invent dishes, prices, discounts or facts. "
            "If you don't know, say a staff member will help. "
            "You cannot add dishes yourself: if the guest wants something, tell them to say the dish name."
        )

    def _ai_answer(self, text, follow=""):
        """Ask the local AI in the background. Returns False if the AI is not available."""
        if not self.ai or not self.ai.ready:
            return False
        conv, state, lang = self._conv, self.state, self.lang
        messages = [{"role": "system", "content": self._system_prompt()}]
        for who, said in list(self.history)[-6:]:
            messages.append({"role": "assistant" if who == "robot" else "user", "content": said})
        if messages[-1]["content"] != text:
            messages.append({"role": "user", "content": text})
        self.thinking = True
        self._push_state()

        def work():
            t0 = time.time()
            answer = self.ai.ask(messages) or ""
            answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.S)
            answer = re.sub(r"[*_#`>\[\]]", "", answer).strip()
            sentences = re.findall(r"[^.!?؟]+[.!?؟]?", answer)
            answer = " ".join(s.strip() for s in sentences[:3]).strip()[:320]
            print(f"  [ai] {time.time() - t0:.1f}s: {answer}")
            with self._lock:
                self.thinking = False
                if conv != self._conv or state != self.state:
                    self._push_state()
                    return                         # guest changed / conversation moved on
                self.lang = lang
                if not answer:
                    answer = self.t("ai_fail")
                ends_q = answer.rstrip().endswith(("?", "؟"))
                self.say(answer + ("" if ends_q or not follow else " " + follow))
                self._push_state()

        threading.Thread(target=work, daemon=True).start()
        return True

    # ------------------------------------------------------------ job queue
    def _add_job(self, kind, **kw):
        prio = 0 if kind == "kitchen" else 1
        if kind == "guest" and any(j["kind"] == "guest" for j in self.queue):
            return None                               # somebody is already waiting
        job = {"id": next(self._ids), "kind": kind, "prio": prio, "at": time.time(),
               "table": kw.get("table"), "order_id": kw.get("order_id"), "label": kw.get("label", "")}
        self.queue.append(job)
        self.queue.sort(key=lambda j: (j["prio"], j["at"]))
        self._push_state()
        return job

    def _job_done(self):
        if self.job and self.job["kind"] == "guest":
            self._last_guest_done = time.time()
        self.job = None
        self._next()

    def _next(self):
        """Pick the next job, or go home to reception."""
        if self.state == "off":
            return
        if not self.queue:
            if self.where != "reception":
                self._go("home", "reception")
            else:
                self.state = "wait"
                self.lang = self.default_lang
                self._push_state()
            return
        job = self.queue[0]
        if job["kind"] == "guest" and self.where != "reception":
            self._go("home", "reception")              # guests are greeted at reception
            return
        people = getattr(self.camera, "people_now", 0) if self.camera else 0
        if (job["kind"] == "kitchen" and self.state == "wait" and self.where == "reception"
                and (people > 0 or any(j["kind"] == "guest" for j in self.queue))):
            self.lang = self.default_lang
            self.say(self.t("be_right_back"))          # guests at reception, but the kitchen goes first
        self.queue.pop(0)
        self.job = job
        if job["kind"] == "guest":
            self._greet()
        else:
            self._start_kitchen(job)

    def _go(self, state, target):
        """Drive somewhere (through the center point). Without a camera it 'arrives' after 3 s (simulation)."""
        self.state = state
        self._step_started = time.time()
        self._touch()
        self._dest = target
        if self._can_drive():
            try:
                self.navigator.goto(target)
                self._push_state()
                return
            except ValueError:
                self.notify(f"⚠️ No marker for {target} - set it in config.py MARKERS")
        threading.Timer(3.0, self._sim_arrive, args=(state,)).start()
        self._push_state()

    def _sim_arrive(self, state):
        with self._lock:
            if self.state == state:
                self._arrived()

    def _arrived(self, lost=False):
        st = self.state
        dest = getattr(self, "_dest", None)
        if dest:
            self.where = dest
        if lost:
            self.notify(f"⚠️ Robot could not find the marker for {dest} - continuing as if it arrived")
        if st == "home":
            self.state = "wait"
            self.lang = self.default_lang
            self._push_state()
            self._next()
        elif st == "guiding":
            self._arrived_at_table(lost)
        elif st == "to_kitchen":
            self._at_kitchen()
        elif st == "delivering":
            self._serve()
        elif st == "command":
            self.state = "wait"
            if lost:
                self.where = ""
            if lost or dest != "reception":                # back home: no announcement every time
                self.say(self.t("cmd_lost" if lost else "cmd_there", place=self._place(dest)))
            self._push_state()

    def stopped_from_dashboard(self):
        with self._lock:
            if self.state == "command":
                self.state = "wait"
                self.say(self.t("cmd_stop"))
                self._push_state()

    # ------------------------------------------------------------ direct commands ("go to table 2")
    def _place(self, target):
        m = re.match(r"table(\d+)$", target or "")
        if self.lang == "ar":
            return f"طاولة {m.group(1)}" if m else {"kitchen": "المطبخ", "reception": "نص المطعم"}.get(target, target)
        return f"table {m.group(1)}" if m else f"the {target}"

    def command(self, target):
        """Voice command or dashboard button. The robot always answers out loud."""
        with self._lock:
            nav = self.navigator
            m = re.match(r"table(\d+)$", target)
            if (m and int(m.group(1)) not in self.tables) or \
                    (not m and target not in ("kitchen", "reception", "center", "follow", "stop")):
                return self.say(self.t("cmd_unknown"))
            if target != "stop" and not self._can_drive():
                return self.say(self.t("cmd_blind"))
            self._reset(free_table=True)
            self._conv += 1
            self.job = None
            self._touch()
            if target == "center":
                target = "reception"                       # the middle IS the reception
            if target in ("stop", "follow"):
                self.state = "wait"
                if target == "stop":
                    nav.stop("Stopped by voice command")
                else:
                    nav.goto("follow")
                    self.where = ""
                self.say(self.t("cmd_" + target))
                return self._push_state()
            self.say(self.t("cmd_go", place=self._place(target)))
            self._go("command", target)

    # ------------------------------------------------------------ control from the dashboards
    def start_reception(self):
        """Service ON: go to reception and wait for guests (jobs already queued are kept)."""
        with self._lock:
            self._reset(free_table=True)
            self.state = "wait"
            self.job = None
            self._touch()
            self._next()
            self._push_state()

    def at_reception(self):
        """Staff put the robot on the center point by hand."""
        with self._lock:
            self.where = "reception"
            self._push_state()

    def stop(self):
        with self._lock:
            self._reset(free_table=True)
            self.state = "off"
            self.job = None
            self._push_state()

    def new_guest(self):
        """Admin / robot screen button: start a conversation right here, right now."""
        with self._lock:
            if self.state == "off":
                self.state = "wait"
            self.job = {"id": next(self._ids), "kind": "guest", "prio": 1, "at": time.time(),
                        "table": None, "order_id": None, "label": "button"}
            self._greet()

    def tap_start(self):
        with self._lock:
            if self.state in ("wait", "home", "off"):
                self.new_guest()

    def person_seen(self):
        """Camera saw somebody at reception."""
        with self._lock:
            if self.state != "wait" or self.where != "reception":
                return False
            if time.time() - self._last_guest_done < getattr(self.cfg, "GREET_COOLDOWN_S", 25):
                return False
            if self._add_job("guest", label="camera"):
                print("  [robot] person at reception -> greeting")
                self._next()
                return True
            return False

    def kitchen_call(self, table=None, order_id=None):
        """Kitchen pressed 'Call robot' (optionally for a table / order)."""
        with self._lock:
            if self.job and self.job["kind"] == "kitchen" and self.state == "at_kitchen" and table:
                self.job["table"] = int(table)            # already here: just tell it where to go
                self.job["order_id"] = order_id
                return self.loaded(table, order_id)
            for j in self.queue:
                if j["kind"] == "kitchen" and (not table or j["table"] in (None, table)):
                    j["table"] = j["table"] or table
                    j["order_id"] = j["order_id"] or order_id
                    self._push_state()
                    return j
            job = self._add_job("kitchen", table=int(table) if table else None, order_id=order_id,
                                label=f"Table {table}" if table else "")
            if self.state == "off":
                self.state = "wait"
            if self.state in ("wait", "home"):        # free (or just driving home): go to the kitchen now
                self._next()
            return job

    def loaded(self, table=None, order_id=None):
        """Kitchen put the food on the robot and pressed Go."""
        with self._lock:
            if self.state != "at_kitchen" or not self.job:
                return None
            table = int(table or self.job.get("table") or 0)
            if not table:
                self.notify("⚠️ Which table? Press the table button on the ticket")
                return None
            self.job["table"] = table
            self.job["order_id"] = order_id or self.job.get("order_id")
            self.lang = self.table_lang.get(table, self.default_lang)
            self._go("delivering", f"table{table}")
            return self.job

    def taken(self):
        """Guests took the food (button on the robot screen / dashboard)."""
        with self._lock:
            if self.state == "serving":
                self._finish_serving()

    def cancel_job(self, job_id):
        with self._lock:
            self.queue = [j for j in self.queue if j["id"] != int(job_id)]
            self._push_state()

    def skip(self):
        """Pretend the robot arrived (when it can't find a marker)."""
        with self._lock:
            if self.state in TRAVEL_STATES:
                if self._can_drive() and self.navigator.mode == "goto":
                    self.navigator.stop("Skipped from the dashboard - continuing the job")
                self._arrived()
            elif self.state == "serving":
                self._finish_serving()

    def choose_lang(self, lang):
        """عربي / English button on the robot screen."""
        with self._lock:
            if lang not in TEXT:
                return
            changed = self._set_lang(lang)
            if self.job and self.table:
                self.table_lang[self.table] = lang
            if not changed or self.state in ("off", "wait", "home") or self.state in TRAVEL_STATES:
                return self._push_state()
            follow = {"ask_party": "party_follow", "settling": "ask", "take_order": "ask",
                      "confirm": "confirm_follow"}.get(self.state)
            if self.state == "confirm":
                return self.say(self.t("lang_switch") + self.t("confirm", cart=self._cart_text()))
            self.say(self.t("lang_switch") + (self.t(follow) if follow else ""))
            self._push_state()

    def set_busy(self, table, busy=True):
        with self._lock:
            (self.busy.add if busy else self.busy.discard)(int(table))
            self._push_state()

    # ------------------------------------------------------------ events
    def on_robot_event(self, event):
        kind = event.get("kind")
        with self._lock:
            if self.state in TRAVEL_STATES and kind in ("arrived", "lost"):
                self._arrived(lost=(kind == "lost"))

    # little conversations that need no internet (when Gemini can't be reached)
    CHAT = [
        (r"نكت[ةه]|ضحكن|نكته", [
            "مرة روبوت راح عالدكتور، قاله: دكتور، كل ما بشوف مي بخاف. قاله: طبيعي، ولا تقرّب عالجلي.",
            "سألوا البطارية: ليش زعلانة؟ قالت: كل الناس بتتذكرني بس لما افضى.",
            "واحد طلب مني شاي بلا سكر، جبتله ياه بلا شاي كمان. قال بحب المفاجآت.",
            "شيف سأل شيف: شو سر طبختك؟ قاله: السر إنو ما حدا يشوفني وأنا عم اطبخ."]),
        (r"لغز|حزور|فزور", [
            "شو الشي يلي كل ما أخدت منه بيكبر؟ فكروا. الجواب: الحفرة!",
            "إلو سنان وما بيعض، شو هو؟ المشط!",
            "بيمشي بلا رجلين وبيبكي بلا عيون. مين هو؟ الغيمة! لو قلتوا أنا كنت بزعل."]),
        (r"كيفك|شلونك|شو اخبارك|كيف حالك", [
            "بطاريتي تمانين بالمية ومزاجي مية وعشرة! وأنتو؟", "تمام التمام، العجلات مزيتة والقلب فاضي.", "رايق متل قهوة الصبح."]),
        (r"مين انت|شو اسمك|عرفن.? عن حالك|اسمك", [
            "أنا أوبالايد، نادل بعجلات. لا بتعب ولا باكل من صحون الزباين.", "اسمي أوبالايد، على اسم حجر الأوبالايت يلي بيغيّر لونه بالضو."]),
        (r"مين صنعك|مين عملك|مين سواك|مين اخترعك", [
            "فريق أوبالز: دعاء وإسراء، بإشراف نادي HMK بجامعة دمشق. وكتير قهوة.", "إسراء ودعاء من فريق أوبالز. هنن سهروا، وأنا صرت حلو."]),
        (r"بتحبن|بحبك", ["وأنا كمان! حاسس دارتي سخنت.", "يا الله، هلأ بيصير عندي شورت بالقلب."]),
        (r"شكرا|يسلمو|تسلم|مشكور", ["ولو، تكرم عينك!", "على راسي، بس بلا مي لو سمحت."]),
        (r"بتاكل|بتنام|تعبان", ["أكلي كهربا وتحليتي ضو شمس.", "بنام لما تخلص البطارية، يعني نوم إجباري."]),
        (r"غني|رقص|ارقص", ["صوتي أحلى وأنا ساكت، بس برقصلكم بعيوني!", "برقص بس لا تصوروني، بستحي."]),
    ]

    def _small_talk(self, text):
        clean = re.sub(r"[أإآ]", "ا", re.sub(r"[\u064B-\u0652]", "", text))
        for pattern, answers in self.CHAT:
            if re.search(pattern, clean):
                left = [x for x in answers if x not in self._told] or answers
                if left is answers:
                    self._told.difference_update(answers)
                pick = random.choice(left)
                self._told.add(pick)
                follow = {"ask_party": "party_follow", "take_order": "ask", "confirm": "confirm_follow"}.get(self.state)
                return pick + (" " + self.t(follow) if follow else "")
        return None

    def heard(self, text, source="mic", lang=None):
        text = (text or "").strip()
        if not text:
            return
        with self._lock:
            lang = lang or nlu.detect_lang(text)
            print(f"  [voice] heard ({source}, {lang}, state={self.state}): {text}")
            self._log("guest", text, source)
            self._touch()
            cmd = nlu.command(text)
            if cmd:                                   # works even when the service is off
                self._set_lang(lang)
                return self.command(cmd)
            st = self.state
            chat = self._small_talk(text) if lang == "ar" else None
            if chat:
                return self.say(chat)
            if st == "off":
                return
            ints = nlu.intents(text)
            switched = ""
            if "english" in ints and self.lang != "en":
                lang = "en"
            elif "arabic" in ints and self.lang != "ar":
                lang = "ar"
            if self._set_lang(lang) and st in GUEST_STATES and len(text.split()) <= 3 and ints & {"english", "arabic"}:
                switched = self.t("lang_switch")
            if st in ("wait", "home"):
                return self.new_guest()
            if st == "ask_party":
                return self._handle_party(text, switched)
            if st == "guiding":
                if "waiter" in ints:
                    return self._call_waiter()
                return self.say(self.t("guiding_wait"))
            if st == "settling":
                self.state = "take_order"
                if nlu.parse_items(text, self.get_menu()) or "waiter" in ints:
                    return self._handle_order(text)
                self.say(switched + self.t("ready", examples=self._examples()))
                return self._push_state()
            if st == "take_order":
                return self._handle_order(text)
            if st == "confirm":
                return self._handle_confirm(text)
            if st == "serving":
                if ints & {"got_it", "done", "yes"}:
                    return self._finish_serving()
                if "waiter" in ints:
                    return self._call_waiter()
                return self.say(self.t("serve_wait"))
            if st == "at_kitchen":
                if ints & {"yes", "ready"}:
                    return self.loaded()
                return None

    # ------------------------------------------------------------ guest job
    def _greet(self):
        self._reset(free_table=True)
        self._conv += 1
        self.history.clear()
        self._touch()
        if not self.is_open():
            self.state = "wait"
            self.say(self.t("closed", hello=self.hello(), open=self._open_time_words()))
            self.job = None
            self._push_state()
            return
        self.state = "ask_party"
        self.say(self.t("greet", hello=self.hello()))
        self._push_state()

    def _handle_party(self, text, prefix=""):
        n = nlu.find_number(text)
        if not n and len(text.split()) >= 3 and self._ai_answer(text, follow=self.t("party_follow")):
            return
        if not n:
            self.fails += 1
            if self.fails < 4:                     # keeps asking (friendly) until it knows
                self.say(prefix + self.t("party_again"))
                return
            n = 2
        self.party = min(n, 20)
        free = [t for t in self.tables if t not in self.busy]
        if not free:
            self.say(self.t("full"))
            self.notify(f"🚪 {self.party} guests at reception - no free table")
            self.state = "wait"
            self._job_done()
            return
        self.table = free[0]
        self.busy.add(self.table)
        self.table_lang[self.table] = self.lang
        self.fails = 0
        self.say(self.t("guide_drive" if self._can_drive() else "guide_static", table=self.table))
        self._go("guiding", f"table{self.table}")

    def _arrived_at_table(self, lost=False):
        self.fails = 0
        self._touch()
        self.state = "take_order"
        self.say(self.t("at_table", first="", table=self.table, examples=self._examples()))
        self._push_state()

    def _handle_order(self, text):
        menu = self.get_menu()
        ints = nlu.intents(text)
        items = nlu.parse_items(text, menu)

        if "waiter" in ints:
            return self._call_waiter()
        if "bill" in ints and not items:
            self.notify(f"🧾 Table {self.table} asked for the bill")
            return self.say(self.t("bill"))
        if "price" in ints and items:
            parts = [self.t("price_item", name=self._name(i), price=self._price(i["price"])) for i, _ in items]
            return self.say(self.t("price", items=self._join(parts)))
        if "remove" in ints and items:
            removed = []
            for item, _ in items:
                if item["id"] in self.cart:
                    self.cart.pop(item["id"])
                    removed.append(self._name(item))
            self.last_item = next(reversed(self.cart), None)
            self._push_state()
            if removed:
                return self.say(self.t("removed", items=self._join(removed)))
            return self.say(self.t("not_in_cart"))
        if items:
            return self._add_items(items)

        cats = nlu.categories_in(text)
        if "menu" in ints or cats:
            return self.say(self._menu_text(cats))
        if "more" in ints and self.last_item and nlu.find_number(text):
            item = next((m for m in menu if m["id"] == self.last_item), None)
            if item:
                return self._add_items([(item, nlu.find_number(text))])
        if ints & {"done", "no", "yes", "bill"}:
            if not self.cart:
                return self.say(self.t("nothing_yet"))
            return self._ask_confirm()
        if "repeat" in ints:
            return self.say(self._cart_text() + " " + self.t("anything_else") if self.cart else self.t("ask"))
        if ints & {"greet", "ready"}:
            return self.say(self.t("hello_again"))

        follow = self.t("anything_else") if self.cart else self.t("ask")
        if len(text.split()) >= 2 and self._ai_answer(text, follow=follow):
            return
        self.fails += 1
        if self.fails >= 2:
            self.publish("voice_show_menu", {"table": self.table})
            self.say(self.t("not_understood2"))
        else:
            self.say(self.t("not_found") + self._menu_text([], short=True))

    def _add_items(self, items):
        added, sold_out = [], []
        for item, qty in items:
            if not item.get("available", 1):
                sold_out.append(self._name(item))
                continue
            self.cart[item["id"]] = self.cart.get(item["id"], 0) + qty
            self.last_item = item["id"]
            added.append(nlu.qty_phrase(qty, self._name(item), self.lang))
        self.fails = 0
        parts = []
        if added:
            parts.append(self.t("added", items=self._join(added)))
        if sold_out:
            parts.append(self.t("sold_out", items=self._join(sold_out)))
            alt = self._alternatives(items)
            if alt:
                parts.append(self.t("alt", items=alt))
        parts.append(self.t("anything_else"))
        self._push_state()
        self.say(" ".join(parts))

    def _ask_confirm(self):
        self.state = "confirm"
        self.say(self.t("confirm", cart=self._cart_text()))
        self._push_state()

    def _handle_confirm(self, text):
        ints = nlu.intents(text)
        items = nlu.parse_items(text, self.get_menu())
        if items or "remove" in ints:
            self.state = "take_order"
            return self._handle_order(text)
        if "yes" in ints or ("done" in ints and "no" not in ints):
            note = f"🎤 voice order (robot, {'Arabic' if self.lang == 'ar' else 'English'})"
            order = self.place_order(self.table, list(self.cart.items()), note)
            if not order:
                self.state = "take_order"
                return self.say(self.t("order_fail"))
            self.say(self.t("placed", id=order["id"]))
            print(f"  [voice] order #{order['id']} placed for table {self.table}")
            self.cart.clear()
            self.table = None          # the table stays busy until staff mark it free
            self._job_done()           # next job, or back to reception
            return
        if "no" in ints:
            self.state = "take_order"
            self._push_state()
            return self.say(self.t("change"))
        if len(text.split()) >= 3 and self._ai_answer(text, follow=self.t("confirm_follow")):
            return
        self.say(self.t("confirm_again"))

    def _call_waiter(self):
        where = f"Table {self.table}" if self.table else ("Reception" if self.where == "reception" else self.where)
        self.notify(f"🙋 {where} is asking for a waiter")
        self.say(self.t("waiter"))

    # ------------------------------------------------------------ kitchen job
    def _start_kitchen(self, job):
        self.lang = self.default_lang
        self._go("to_kitchen", "kitchen")

    def _at_kitchen(self):
        self.state = "at_kitchen"
        self._touch()
        self.lang = self.default_lang
        table = self.job.get("table") if self.job else None
        self.say(self.t("kitchen_hello_table", table=table) if table else self.t("kitchen_hello"))
        self.notify(f"🤖 Robot is at the kitchen{' for Table ' + str(table) if table else ''} - "
                    "put the food on it and press 'Go'")
        self._push_state()

    def _serve(self):
        self.state = "serving"
        self._touch()
        table = self.job.get("table") if self.job else None
        self.lang = self.table_lang.get(table, self.default_lang)
        self.say(self.t("serve"))
        self.publish("robot_serving", {"table": table})
        self._push_state()

    def _finish_serving(self):
        job = self.job or {}
        self.say(self.t("serve_done"))
        if job.get("order_id") and self.mark_served:
            try:
                self.mark_served(job["order_id"])
            except Exception as e:
                print("  [voice] could not mark served:", e)
        self.notify(f"✅ Food delivered to Table {job.get('table', '?')}")
        self._job_done()

    # ------------------------------------------------------------ texts
    def _cart_text(self):
        menu = {m["id"]: m for m in self.get_menu()}
        parts, total = [], 0.0
        for item_id, qty in self.cart.items():
            m = menu.get(item_id)
            if m:
                parts.append(nlu.qty_phrase(qty, self._name(m), self.lang))
                total += m["price"] * qty
        return self.t("cart", items=self._join(parts), total=self._price(total))

    def _menu_text(self, cats, short=False):
        groups = OrderedDict()
        for m in self.get_menu():
            if m.get("available", 1) and (not cats or m["category"] in cats):
                groups.setdefault(m["category"], []).append(self._name(m))
        if not groups:
            return self.t("ask")
        names_of = nlu.CATEGORY_NAMES_AR if self.lang == "ar" else nlu.CATEGORY_NAMES
        if short:
            names = [n for g in groups.values() for n in g[:2]][:6]
            return self.t("menu_short", items=self._join(names))
        if not cats and len(groups) > 1:            # short overview instead of reading everything
            mains = groups.get("Mains") or next(iter(groups.values()))
            return self.t("menu_overview", cats=self._join([names_of.get(c, c) for c in groups]),
                          mains=self._join(mains[:4]))
        sep = "، " if self.lang == "ar" else ". "
        parts = [f"{names_of.get(c, c)}: {self._join(n)}" for c, n in groups.items()]
        return self.t("menu_lead") + sep.join(parts) + self.t("menu_tail")

    def _examples(self):
        menu = [m for m in self.get_menu() if m.get("available", 1)]
        main = next((self._name(m) for m in menu if m["category"] == "Mains"), None)
        drink = next((self._name(m) for m in menu if m["category"] == "Drinks"), None)
        return self.t("example_fmt", main=main, drink=drink) if main and drink else self.t("example")

    def _alternatives(self, items):
        cats = {i["category"] for i, _ in items if not i.get("available", 1)}
        names = [self._name(m) for m in self.get_menu()
                 if m.get("available", 1) and m["category"] in cats and m["id"] not in self.cart]
        return self._join(names[:2])

    # ------------------------------------------------------------ helpers
    def say(self, text):
        print(f"  [voice] robot ({self.lang}): {text}")
        self._log("robot", text)
        audio = None
        if self.on_say:
            try:
                audio = self.on_say(text, self.lang)
            except Exception as e:
                print("  [voice] tts error:", e)
        self.publish("voice_say", {"text": text, "lang": self.lang, "audio": audio,
                                   "table": self.table, "state": self.state})

    def _log(self, who, text, source=None):
        entry = {"who": who, "text": text, "at": time.strftime("%H:%M:%S"), "source": source, "lang": self.lang}
        self.log.append(entry)
        self.history.append((who, text))
        if who == "guest":
            self.publish("voice_heard", entry)

    def _reset(self, free_table=False):
        if free_table and self.table and self.state in GUEST_STATES:
            self.busy.discard(self.table)      # conversation abandoned before ordering
        self.table = None
        self.party = None
        self.cart.clear()
        self.last_item = None
        self.fails = 0
        self.thinking = False

    def _touch(self):
        self._last_activity = time.time()

    def _can_drive(self):
        return bool(self.camera and self.camera.online and self.camera.aruco)

    def _push_state(self):
        self.publish("voice_state", self.info())

    def _watchdog(self):
        """Never get stuck: continue after a lost robot, give up on silent guests, time out serving."""
        while True:
            time.sleep(2)
            with self._lock:
                now = time.time()
                idle = now - self._last_activity
                if self.state in TRAVEL_STATES and now - self._step_started > 150:
                    self._arrived(lost=True)
                elif self.state in ("ask_party", "take_order", "confirm") and idle > self.idle_reset:
                    print(f"  [voice] no answer for {self.idle_reset}s - job ends")
                    self._reset(free_table=True)
                    self._job_done()
                elif self.state == "settling" and idle > max(self.idle_reset, 180):
                    self.state = "take_order"
                    self.say(self.t("ready", examples=self._examples()))
                    self._touch()
                elif self.state == "serving" and idle > self.serve_wait:
                    self._finish_serving()

    def info(self):
        with self._lock:
            menu = {m["id"]: m for m in self.get_menu()}
            cart = [{"id": i, "name": menu[i]["name"] if i in menu else str(i),
                     "name_ar": (menu[i].get("name_ar") or "") if i in menu else "",
                     "qty": q, "price": menu[i]["price"] if i in menu else 0}
                    for i, q in self.cart.items()]
            job = dict(self.job) if self.job else None
            return {
                "state": self.state,
                "state_label": STATE_LABEL["en"].get(self.state, self.state),
                "state_ar": STATE_LABEL["ar"].get(self.state, self.state),
                "lang": self.lang,
                "where": self.where,
                "job": job,
                "queue": [dict(j, wait_s=round(time.time() - j["at"])) for j in self.queue],
                "thinking": self.thinking,
                "open": self.is_open(),
                "ai": self.ai.info() if self.ai else {"ready": False, "status": "off"},
                "table": self.table or (job or {}).get("table"),
                "party": self.party,
                "cart": cart,
                "total": round(sum(c["qty"] * c["price"] for c in cart), 2),
                "busy_tables": sorted(self.busy),
                "tables": self.tables,
                "log": list(self.log)[-30:],
            }
