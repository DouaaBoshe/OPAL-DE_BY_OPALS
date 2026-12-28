<div align="center" dir="rtl">

<img src="docs/images/hero.jpg" alt="أوبالايد، الروبوت النادل الذكي" width="100%">

# OPAL!DE

**روبوت نادل ذكي يستقبل الزبائن باللهجة السورية، ويرافقهم إلى الطاولة، ويأخذ الطلب بالصوت، ثم يوصل الطعام.**

نادل في النهار، حارس في الليل.

Python · Flask · OpenCV / ArUco · ESP32-S3 · Gemini Live

[الديمو والبوستر والتقرير (Google Drive)](https://drive.google.com/drive/folders/1qI5AWPCaVOAq3PzklOkFcmBGgo3NJkPS) · [البوستر](docs/poster.jpg) · [العرض التقديمي 3D](presentation/) · [التقرير (PDF)](docs/report_full_ar.pdf)

[English](README.md) · **العربية**

</div>

---

<div dir="rtl">

## ماذا يفعل؟

يقضي النادل معظم وقته في المشي. يتولى أوبالايد هذا المشي، ليتفرغ الناس للعناية بالناس.

| المهمة | الشرح |
|---|---|
| **الاستقبال** | يرى الزبون عند الاستقبال، فيرحب به ويسأله عن عدد الأشخاص |
| **المرافقة** | يختار طاولة فارغة ويمشي إليها، والزبائن خلفه |
| **أخذ الطلب بالصوت** | حديث طبيعي باللهجة السورية أو الإنجليزية، ثم يؤكد الطلب ويرسله إلى المطبخ |
| **التوصيل** | يستدعيه المطبخ، ويضع الطاقم الطعام على الصينية، فينقله إلى الطاولة الصحيحة |
| **اتبعني** | يمشي خلف نادل يحمل علامة «النادل» على مسافة 50 سم، ولا يرجع إلى الخلف أبداً |
| **تفادي العوائق** | يخفف سرعته، ويقف قبل أي شيء بنحو 10 سم، وينظر يميناً ويساراً ثم يلتف حوله |
| **الحراسة الليلية** | يراقب بالكاميرا بعد الإغلاق، ويرسل تنبيهات مع صور إلى المدير |

لا يحتاج إلى **LiDAR ولا إلى أي تعديل في المكان**: يكفي هاتف وعلامات مطبوعة وحساس مسافة واحد.

## المحتويات

- [المشكلة](#المشكلة)
- [كيف يعمل؟](#كيف-يعمل)
- [العتاد](#العتاد)
- [التشغيل السريع](#التشغيل-السريع)
- [الصفحات](#الصفحات)
- [الملاحة](#الملاحة)
- [المحادثة](#المحادثة)
- [كود السيارة](#كود-السيارة)
- [الإعدادات](#الإعدادات)
- [واجهة API](#واجهة-api)
- [هيكلية المستودع](#هيكلية-المستودع)
- [العرض والملفات](#العرض-والملفات)
- [حل المشاكل](#حل-المشاكل)
- [الخصوصية والأمان](#الخصوصية-والأمان)
- [الحدود والخطوات القادمة](#الحدود-والخطوات-القادمة)
- [الفريق](#الفريق)

## المشكلة

- **ضغط العمل:** تتأخر الطلبات في أوقات الذروة.
- **أخطاء النقل:** تضيع التفاصيل بين الطاولة والمطبخ.
- **ليل بلا حراسة:** الكاميرا الثابتة لا تتحرك، ولا أحد يتجول في الصالة بعد الإغلاق.
- **حلول غالية:** روبوتات الخدمة التجارية مكلفة، وكثيراً ما تحتاج إلى تعديلات في المكان.

لا يحل أوبالايد محل النادل، بل يأخذ عنه المشي ويترك له الجانب الإنساني من الخدمة.

## كيف يعمل؟

ثلاثة أجهزة على شبكة واي فاي واحدة. الهاتف هو وجه الروبوت وعيناه وأذناه وصوته. الحاسوب المحمول هو العقل. ومتحكم ESP32 يحرك العجلات، وله الكلمة الأخيرة في الأمان.

</div>

```mermaid
flowchart LR
    subgraph Robot["الروبوت"]
        PH["الهاتف<br/>وجه وكاميرا ومايكروفون وصوت"]
        ESP["ESP32-S3<br/>4 عجلات Mecanum وحساس مسافة"]
    end
    subgraph Laptop["الحاسوب المحمول"]
        SRV["server.py<br/>Flask + SQLite"]
        CAM["camera.py<br/>علامات ArUco"]
        NAV["robot_nav.py<br/>الملاحة و PID"]
    end
    G["Gemini Live"]
    K["صفحة المطبخ"]
    A["صفحة المدير"]

    PH -- "صور الكاميرا" --> CAM
    CAM --> NAV
    NAV -- "V x y r (UDP)" --> ESP
    ESP -- "المسافة" --> NAV
    PH <-- "الصوت" --> G
    PH <-- "الطلبات والحركة" --> SRV
    SRV <--> NAV
    SRV <-- "تحديث لحظي" --> K
    SRV <-- "تحديث لحظي" --> A
```

<div dir="rtl">

رحلة زبون واحد، من الباب حتى وصول الطعام:

</div>

```mermaid
sequenceDiagram
    actor Guest as الزبون
    participant R as أوبالايد
    participant K as المطبخ
    R->>Guest: أهلاً وسهلاً! كم عددكم؟
    Guest->>R: أربعة
    R->>Guest: أنتم على الطاولة 1، اتبعوني
    Note over R: يمشي إلى علامة الطاولة 1
    R->>Guest: ماذا تحبون أن تطلبوا؟
    Guest->>R: برغر عدد 2 وليمون بالنعنع
    R->>Guest: برغر عدد 2 وليمون بالنعنع، صحيح؟
    Guest->>R: نعم
    R->>K: طلب للطاولة 1
    Note over R: يعود إلى الاستقبال
    K->>R: الطعام جاهز
    R->>Guest: وصل طلبكم، صحتين وعافية!
```

<div dir="rtl">

## العتاد

<img src="docs/images/assembly.gif" alt="تركيب الروبوت قطعة قطعة" width="640">

| القطعة | التفاصيل |
|---|---|
| المتحكم | ESP32-S3 |
| العجلات | 4 عجلات Mecanum بمحركات DC: إلى الأمام والجانب والقطر، ودوران في المكان |
| دارات المحركات | دارتان من نوع H-bridge مزدوج (ENA / IN1 / IN2 / IN3 / IN4 / ENB) |
| المسافة | حساس HC-SR04 بالأمواج فوق الصوتية في المقدمة |
| الصوت | زمور (Buzzer) |
| الطاقة | 3 بطاريات ليثيوم 18650 ومنظمات جهد |
| الهيكل | قاعدة أكريليك، وإطار وصينية وغطاء وحامل هاتف بطباعة ثلاثية الأبعاد (Bambu Lab A1) |
| الوجه والعيون والصوت | هاتف أندرويد مثبت على الحامل |
| العقل | حاسوب محمول بنظام Windows (تكفي ذاكرة 8 غيغابايت، ولا يحتاج إلى بطاقة رسوميات) |

### التوصيل

| أرجل ESP32-S3 | توصل إلى |
|---|---|
| 1, 2, 3 | الدارة اليسرى: ENA, IN1, IN2 (العجلة الأمامية اليسرى) |
| 4, 5, 6 | الدارة اليسرى: ENB, IN3, IN4 (العجلة الخلفية اليسرى) |
| 7, 8, 9 | الدارة اليمنى: ENA, IN1, IN2 (العجلة الخلفية اليمنى) |
| 10, 11, 12 | الدارة اليمنى: ENB, IN3, IN4 (العجلة الأمامية اليمنى) |
| 15 | الزمور |
| 16 و 21 | حساس المسافة: TRIG على 16، و ECHO على 21 |

> تعطي رجل ECHO في حساس HC-SR04 جهد 5 فولت عندما يعمل الحساس على 5 فولت، بينما يعمل ESP32-S3 على 3.3 فولت. استخدموا مقسم جهد على ECHO.

اتجاهات العجلات وتوازن سرعتها في أعلى الملف <code dir="ltr">OPALS.ino</code> (<code dir="ltr">invLF</code> و <code dir="ltr">scaleLF</code> وغيرهما). إذا دارت عجلة بالاتجاه الخاطئ، فغيّروا الاتجاه هناك وليس في الأسلاك.

### العلامات

اطبعوا [<code dir="ltr">software/markers.pdf</code>](software/markers.pdf) بمقاس **100%** (وليس «ملاءمة الصفحة»). يجب أن يكون ضلع المربع الأسود 15 سم تماماً. القاموس المستخدم: <code dir="ltr">DICT_4X4_50</code>.

| الرقم | المكان |
|---|---|
| 1, 2, 3 | الطاولات 1 و 2 و 3 |
| 4 | الاستقبال (اختياري) |
| 5 | المطبخ |
| 6 | النادل، لميزة «اتبعني» |

ضعوا الطاولات الثلاث والمطبخ في زوايا مربع، وعلامة كل منها باتجاه المنتصف. مكان الروبوت **في المنتصف**، وهو الاستقبال:

</div>

```
table 1 ------------- table 2
   |                     |
   |        robot        |
   |                     |
kitchen ------------- table 3
```

<div dir="rtl">

## التشغيل السريع

### 1. السيارة

1. افتحوا <code dir="ltr">firmware/OPALS/OPALS.ino</code> في Arduino IDE، واختاروا لوحة **ESP32-S3**.
2. اكتبوا اسم شبكتكم وكلمة السر في <code dir="ltr">HOME_SSID</code> و <code dir="ltr">HOME_PASSWORD</code>. يجب أن تكون الشبكة **2.4GHz** وفيها إنترنت، وتصلح نقطة اتصال من الهاتف.
3. ارفعوا الكود. عند التشغيل: **صفرة واحدة** تعني أنها اتصلت بشبكتكم، و**صفرتان** تعنيان أنها لم تستطع، ففتحت شبكتها الخاصة <code dir="ltr">Mecanum_Robot_Pro</code>.

### 2. الحاسوب المحمول (Windows)

1. ثبّتوا [Python 3.12](https://www.python.org/downloads/)، وفعّلوا خيار *Add python.exe to PATH*.
2. اكتبوا اسم الشبكة وكلمة السر نفسيهما في <code dir="ltr">software/connect_wifi.bat</code>.
3. اختياري وننصح به: شغّلوا <code dir="ltr">software/install_voice.bat</code> مرة واحدة (نحو 270 ميغابايت)، ليسمع الروبوت ويتكلم من دون إنترنت.
4. انقروا مرتين على <code dir="ltr">software/start_windows.bat</code>. يثبّت المكتبات أول مرة، ثم يشغّل الخادم ويعرض الروابط.

على أنظمة أخرى:

</div>

```bash
cd software
pip install -r requirements.txt
python server.py
```

<div dir="rtl">

إذا لم تفتح الصفحات على الأجهزة الأخرى، فاسمحوا بالمنفذ (PowerShell كمسؤول):

</div>

```powershell
netsh advfirewall firewall add rule name="Opalide 5000" dir=in action=allow protocol=TCP localport=5000
```

<div dir="rtl">

### 3. الهاتف المثبت على الروبوت

1. صلوه بالشبكة نفسها وافتحوا <code dir="ltr">https://&lt;laptop-ip&gt;:5000/customer</code>.
2. سيظهر تحذير لأن الحاسوب يصنع شهادته بنفسه. اختاروا «خيارات متقدمة» ثم «متابعة».
3. المسوا الوجه مرة واحدة، واسمحوا بالكاميرا والمايكروفون.
4. افتحوا ⚙ والصقوا مفتاح Gemini المجاني من [Google AI Studio](https://aistudio.google.com/apikey). يُحفظ المفتاح على الحاسوب المحمول فقط.

### 4. تعليمه المكان

ضعوا الروبوت في المنتصف. من صفحة المدير اضغطوا **«هو بالنص هلأ»** ثم **«احفظ المكان»**. يدور الروبوت دورة كاملة، فيحفظ مكان كل علامة ويتعلم سرعة دورانه الحقيقية.

ليست لديكم سيارة؟ اكتبوا <code dir="ltr">ROBOT_URL = ""</code> في <code dir="ltr">software/config.py</code>، فيعمل كل شيء ما عدا العجلات كمحاكاة.

## الصفحات

| الصفحة | لمن | الرابط |
|---|---|---|
| الوجه | الهاتف المثبت على الروبوت | <code dir="ltr">/customer</code> |
| المنيو | الزبائن | <code dir="ltr">/menu</code> |
| المطبخ | شاشة المطبخ | <code dir="ltr">/kitchen</code> |
| المدير | خريطة حية وكاميرا وقيادة ومبيعات | <code dir="ltr">/admin</code> |
| المتقدمة | الأسعار والأصناف والإحصاءات وتجارب الروبوت | <code dir="ltr">/advanced</code> |
| العرض | عرض محضّر خطوة بخطوة من <code dir="ltr">script.txt</code> | <code dir="ltr">/show</code> |
| فحص العلامات | هل العلامة مقروءة؟ | <code dir="ltr">/scan</code> |

<table>
<tr>
<td width="50%"><img src="docs/images/admin.jpg" alt="صفحة المدير"><br><sub>المدير: خريطة حية وكاميرا الروبوت والمبيعات</sub></td>
<td width="50%"><img src="docs/images/kitchen.jpg" alt="صفحة المطبخ"><br><sub>المطبخ: جديد، قيد التحضير، جاهز للتوصيل</sub></td>
</tr>
<tr>
<td><img src="docs/images/menu.jpg" alt="صفحة المنيو"><br><sub>المنيو: الأطباق على قرص دوّار</sub></td>
<td><img src="docs/images/face.jpg" alt="وجه الروبوت"><br><sub>الوجه على شاشة الهاتف</sub></td>
</tr>
</table>

الأسعار بالليرة السورية الجديدة. يمكن تغييرها من صفحة <code dir="ltr">/advanced</code>، ويظهر السعر الجديد فوراً في المنيو وعند الروبوت.

## الملاحة

قاعدة واحدة: **إذا رأيته فاذهب إليه.** يسأل الروبوت نفسه عشرين مرة في الثانية عن أهم شيء الآن، ويفعله وحده:

| # | الأولوية | ما يفعله |
|---|---|---|
| 1 | الأمان | السيارة لا تجيب: يقف، ويتابع عندما تعود |
| 2 | العائق | ينتظر ويطلب الطريق بلطف، ثم يبحث عن جهة فارغة ويلتف |
| 3 | الوصول | العلامة على بعد 60 سم: يقف |
| 4 | المشي | العلامة ظاهرة: يمشي ويصحح اتجاهه **أثناء** المشي |
| 5 | الاستعادة | اختفت العلامة: يتابع لحظة، ثم ينظر حيث رآها آخر مرة |
| 6 | البحث | لا يعرف مكانها: يدور 45° في كل مرة حتى تظهر |

- **المسافة والزاوية** تُحسبان من حجم العلامة ومكانها في صورة كاميرا الهاتف.
- **التوجيه** بمتحكم PID على زاوية الكاميرا (<code dir="ltr">PID_KP</code> و <code dir="ltr">PID_KI</code> و <code dir="ltr">PID_KD</code>). ويأخذ في الحساب العمر الحقيقي لكل صورة، فلا ينحرف بسبب تأخر الواي فاي.
- **معايرة ذاتية:** يقيس سرعة دورانه ومشيه في كل رحلة، ويزيد القوة إذا لم تتحرك العجلات.
- **طبقتان للفرملة:** يخفف الحاسوب السرعة قرب العائق، ويقف ESP32 وحده حتى لو انقطع الحاسوب أو الواي فاي.

## المحادثة

يتصل الهاتف مباشرة بـ **Gemini Live**، صوتاً بصوت. إذا لم يصل الهاتف إلى Google، يمر الصوت عبر الحاسوب (<code dir="ltr">gemini_link.py</code>). وإذا تعذر الاثنان، يعمل نادل احتياطي مبني على قواعد، يسمع بـ Whisper ويتكلم بـ Piper.

لا يدير Gemini الخدمة وحده. يحافظ نظام خطوات في <code dir="ltr">dashboard/live.html</code> (اسمه <code dir="ltr">Serve</code>) على الترتيب: ترحيب، عدد الأشخاص، طاولة، طلب، تأكيد، مطبخ، استقبال. إذا نسي النموذج خطوة، تنفذها الصفحة. في **وضع الشغل** تُقطع الإجابة الطويلة عند أول توقف بعد نحو 5 ثوانٍ، ويعود الروبوت إلى سؤاله. أما **الدردشة الحرة** فبلا هذا الحد.

الأدوات المتاحة لـ Gemini:

| الأداة | عملها |
|---|---|
| <code dir="ltr">take_to_table</code> | يختار طاولة فارغة ويمشي إليها |
| <code dir="ltr">place_order</code> | يرسل الطلب المؤكد إلى المطبخ |
| <code dir="ltr">move_robot</code> | يذهب إلى مكان، أو يقف، أو يتبع النادل |
| <code dir="ltr">look_around</code> | ينظر إلى صورة واحدة من الكاميرا |
| <code dir="ltr">light</code> | يحوّل شاشة الهاتف إلى مصباح |

عدّلوا <code dir="ltr">software/restaurant_info.txt</code> ليعرف الروبوت معلومات مطعمكم (الدوام والعروض والواي فاي). النص الموجود مثال فقط.

## كود السيارة

ينطلق <code dir="ltr">OPALS.ino</code> بالتدريج كي لا يهبط الجهد فتعيد اللوحة تشغيل نفسها. ويقرأ حساس المسافة كل بضعة أجزاء من مئة من الثانية، ويأخذ الوسط من ثلاث قراءات، ويبدأ الفرملة أبكر كلما كانت السرعة أكبر. ويقف إذا سكت الحاسوب.

**HTTP**

</div>

```
/?State=F|B|L|R|FL|FR|BL|BR|CW|CCW|S     move, or S = stop
    &Speed=80..255                        speed
    &W=1                                  stop by itself after 1.5 s without a new command
/?State=V&X=..&Y=..&R=..                  smooth driving, each -255..255 (forward, right, clockwise)
/?State=H                                 buzzer
/?State=A                                 drive alone and avoid obstacles
/status                                   {"robot":"OPALS","ver":20,"dist":45,"wifi":"home", ...}
```

<div dir="rtl">

**UDP، المنفذ 4210** (سريع، ويُستخدم أثناء القيادة)

</div>

```
V x y r    ->  D <distance cm> <moving 0/1> <blocked 0/1>
S          ->  stop
```

<div dir="rtl">

## الإعدادات

كل الإعدادات في <code dir="ltr">software/config.py</code>. أعيدوا تشغيل الخادم بعد أي تغيير. أهمها:

| الإعداد | القيمة | المعنى |
|---|---|---|
| <code dir="ltr">ROBOT_URL</code> | <code dir="ltr">"auto"</code> | يجد السيارة وحده. يمكن كتابة عنوان ثابت، و <code dir="ltr">""</code> تعني محاكاة |
| <code dir="ltr">STOP_DISTANCE_CM</code> | <code dir="ltr">60</code> | المسافة التي يقف عندها قبل علامة الطاولة |
| <code dir="ltr">FOLLOW_DISTANCE_CM</code> | <code dir="ltr">50</code> | المسافة عن النادل في «اتبعني» |
| <code dir="ltr">DRIVE_SPEED</code> | <code dir="ltr">170</code> | قوة القيادة، من 100 إلى 255 |
| <code dir="ltr">PID_KP</code> | <code dir="ltr">2.4</code> | يتمايل يميناً ويساراً: أنقصوها. بطيء في التصحيح: زيدوها |
| <code dir="ltr">AVOID_OBSTACLES</code> | <code dir="ltr">True</code> | عند <code dir="ltr">False</code> ينتظر فقط حتى يفرغ الطريق |
| <code dir="ltr">AUTO_HOME_S</code> | <code dir="ltr">45</code> | ثواني الصمت قبل أن يعود إلى المنتصف |
| <code dir="ltr">TABLES</code> | <code dir="ltr">3</code> | عدد الطاولات |
| <code dir="ltr">OPEN_TIME</code>, <code dir="ltr">CLOSE_TIME</code> | <code dir="ltr">"00:00"</code> | ساعات الدوام |
| <code dir="ltr">GUARD_MODE</code> | <code dir="ltr">"off"</code> | الحراسة الليلية: <code dir="ltr">auto</code> أو <code dir="ltr">on</code> أو <code dir="ltr">off</code> |
| <code dir="ltr">CAMERA_HFOV_DEG</code> | <code dir="ltr">70</code> | زاوية رؤية الكاميرا. صححوها إذا كانت المسافات خاطئة |

مسافة الأمان (10 سم) موجودة في السيارة: <code dir="ltr">SAFE_DIST</code> في <code dir="ltr">OPALS.ino</code>. اجعلوا <code dir="ltr">ROBOT_SAFE_DIST_CM</code> في <code dir="ltr">config.py</code> بالقيمة نفسها.

## واجهة API

تستخدم الصفحات هذه الواجهة نفسها، ويمكنكم استخدامها لشاشاتكم الخاصة. أهم المسارات:

| الطريقة | المسار | الشرح |
|---|---|---|
| GET | <code dir="ltr">/api/menu</code> | كل الأصناف |
| POST | <code dir="ltr">/api/orders</code> | <code dir="ltr">{"table": 1, "items": [{"id": 5, "qty": 2}], "note": ""}</code> |
| GET | <code dir="ltr">/api/orders?active=1</code> | الطلبات المفتوحة |
| POST | <code dir="ltr">/api/orders/&lt;id&gt;/status</code> | <code dir="ltr">{"status": "preparing"}</code> ثم <code dir="ltr">ready</code> ثم <code dir="ltr">served</code> |
| GET | <code dir="ltr">/api/stats</code> | مبيعات اليوم وزواره |
| GET | <code dir="ltr">/api/robot</code> | المكان والمسافة والاتصال وما يفعله الآن |
| POST | <code dir="ltr">/api/robot/goto</code> | <code dir="ltr">{"target": "table1"}</code> أو <code dir="ltr">kitchen</code> أو <code dir="ltr">reception</code> |
| POST | <code dir="ltr">/api/robot/stop</code> | توقف فوراً |
| GET | <code dir="ltr">/api/stream</code> | أحداث مباشرة (Server-Sent Events) |
| GET | <code dir="ltr">/video_feed</code> | صورة الكاميرا المباشرة |

## هيكلية المستودع

| المسار | المحتوى |
|---|---|
| <code dir="ltr">software/</code> | كود الحاسوب: الخادم وعقل الروبوت |
| <code dir="ltr">software/server.py</code> | خادم الويب وقاعدة البيانات والتحديث اللحظي و HTTPS |
| <code dir="ltr">software/robot_nav.py</code> | الملاحة وتوجيه PID والعوائق و«اتبعني» |
| <code dir="ltr">software/camera.py</code> | الكاميرا وعلامات ArUco وعدّ الأشخاص |
| <code dir="ltr">software/robot_finder.py</code> | يجد السيارة على الشبكة |
| <code dir="ltr">software/voice_agent.py</code> | النادل الاحتياطي وقائمة المهام (المطبخ أولاً) |
| <code dir="ltr">software/nlu.py</code> | فهم الطلبات بالسورية والإنجليزية |
| <code dir="ltr">software/voice_input.py</code> | السمع: Whisper |
| <code dir="ltr">software/tts.py</code> | الكلام: Edge TTS، و Piper من دون إنترنت |
| <code dir="ltr">software/gemini_link.py</code> | تمرير Gemini Live عبر الحاسوب |
| <code dir="ltr">software/llm.py</code> | الذكاء النصي للنادل الاحتياطي |
| <code dir="ltr">software/awareness.py</code> | الانتباه للعتمة والطريق المسدود وانقطاع الاتصال |
| <code dir="ltr">software/guard.py</code> | الحراسة الليلية |
| <code dir="ltr">software/showtime.py</code> | وضع العرض، ويشغّل <code dir="ltr">script.txt</code> |
| <code dir="ltr">software/menu_data.py</code> | أسماء الأصناف وكلماتها |
| <code dir="ltr">software/config.py</code> | كل الإعدادات |
| <code dir="ltr">software/restaurant_info.txt</code> | ما يمكن للروبوت أن يقوله للزبائن |
| <code dir="ltr">software/make_markers.py</code> | يصنع <code dir="ltr">markers.pdf</code> |
| <code dir="ltr">dashboard/</code> | كل صفحات الويب، ويعرضها <code dir="ltr">software/server.py</code> |
| <code dir="ltr">dashboard/live.html</code> | الوجه والمحادثة (<code dir="ltr">/customer</code>) |
| <code dir="ltr">dashboard/menu.html</code> | منيو الزبائن |
| <code dir="ltr">dashboard/kitchen.html</code> | شاشة المطبخ |
| <code dir="ltr">dashboard/admin.html</code> | صفحة المدير |
| <code dir="ltr">dashboard/advanced.html</code> | الأسعار والإحصاءات وتجارب الروبوت |
| <code dir="ltr">firmware/OPALS/OPALS.ino</code> | كود السيارة، وهو الذي يُرفع إليها |
| <code dir="ltr">firmware/original/</code>, <code dir="ltr">firmware/old/</code> | نسخ أقدم للرجوع إليها |
| <code dir="ltr">presentation/</code> | عرض تقديمي تفاعلي ثلاثي الأبعاد |
| <code dir="ltr">docs/</code> | التقارير والبوستر والدليل العربي والصور |

أبقوا المجلدين <code dir="ltr">software/</code> و <code dir="ltr">dashboard/</code> جنباً إلى جنب، لأن الخادم يقرأ الصفحات من هناك.

## العرض والملفات

- **العرض التقديمي 3D:** نزّلوا [<code dir="ltr">presentation/OPALIDE_3D.html</code>](presentation/OPALIDE_3D.html) وافتحوه في Chrome أو Edge. هو ملف واحد ولا يحتاج إلى تثبيت. يعرض GitHub كوده فقط، وليس الشرائح.
- **البوستر:** [<code dir="ltr">docs/poster.jpg</code>](docs/poster.jpg)
- **التقرير:** [الكامل، 11 صفحة](docs/report_full_ar.pdf) · [المختصر، صفحتان](docs/report_summary_ar.pdf)
- **دليل الاستخدام باللهجة السورية:** [<code dir="ltr">docs/guide_ar.txt</code>](docs/guide_ar.txt)
- **فيديو الديمو:** في [مجلد Google Drive](https://drive.google.com/drive/folders/1qI5AWPCaVOAq3PzklOkFcmBGgo3NJkPS)

## حل المشاكل

| المشكلة | الحل |
|---|---|
| صفرتان عند التشغيل | اسم الشبكة أو كلمة السر خطأ، أو الشبكة 5GHz. تحتاج السيارة إلى 2.4GHz |
| السيارة غير متصلة | يجب أن يكون الحاسوب والهاتف والسيارة على الشبكة نفسها |
| لا يطلب الهاتف إذن الكاميرا أو المايكروفون | افتحوا الرابط بـ <code dir="ltr">https://</code> وليس <code dir="ltr">http://</code> |
| Gemini لا يجيب | من صفحة المدير اضغطوا **«افحص Gemini»**، فيظهر السبب: إنترنت أو مفتاح أو بلد أو حد مجاني |
| لا يرى العلامة | افحصوها من <code dir="ltr">/scan</code>. زيدوا الإضاءة، واطبعوا بمقاس 100%، ولا تغلفوها ببلاستيك لامع |
| يقف بعيداً عن الطاولة | هذه قيمة <code dir="ltr">STOP_DISTANCE_CM</code>، وتقيسها الكاميرا |
| يقف قبل العوائق بنحو 20 سم | ما زال على السيارة كود قديم. ارفعوا <code dir="ltr">OPALS.ino</code> من جديد |
| يتمايل يميناً ويساراً | أنقصوا <code dir="ltr">PID_KP</code> إلى <code dir="ltr">1.6</code> |
| تعيد اللوحة تشغيل نفسها عند الانطلاق | البطارية ضعيفة. اشحنوها، أو أنقصوا <code dir="ltr">RAMP_UP</code> في <code dir="ltr">OPALS.ino</code> إلى <code dir="ltr">600</code> |

## الخصوصية والأمان

- يحتوي <code dir="ltr">settings.json</code> على مفتاح Gemini. يمنع <code dir="ltr">.gitignore</code> رفعه، ومعه <code dir="ltr">certs/</code> وقاعدة بيانات الطلبات وكل الصور والتسجيلات. **لا ترفعوها أبداً.**
- إذا كتبتم المفتاح في <code dir="ltr">config.py</code>، فاحذفوه قبل كل commit.
- اسم الشبكة وكلمة السر في <code dir="ltr">OPALS.ino</code> و <code dir="ltr">connect_wifi.bat</code> كلمات بديلة. اكتبوا بياناتكم على جهازكم فقط، ولا ترفعوها.
- لشبكة السيارة الاحتياطية <code dir="ltr">Mecanum_Robot_Pro</code> كلمة سر بسيطة مكتوبة في <code dir="ltr">OPALS.ino</code>. غيّروها قبل الاستخدام الحقيقي.
- لا يوجد تسجيل دخول للخادم. شغّلوه على شبكة خاصة فقط، ولا تفتحوه على الإنترنت.
- للروبوت كاميرا ومايكروفون، وتمر المحادثة عبر Google عند استخدام Gemini. أخبروا زبائنكم بذلك.

## الحدود والخطوات القادمة

هذا نموذج أولي لطلاب، وليس منتجاً تجارياً.

- المكان مربع فيه ثلاث طاولات ومطبخ واحد. تحتاج زيادة الطاولات إلى علامات وإعدادات جديدة.
- يعتمد على الرؤية، فيحتاج إلى ضوء وإلى أن تكون العلامات مكشوفة.
- حساس المسافة واحد وينظر إلى الأمام فقط، وقد لا يرى الأشياء الطرية أو الرفيعة أو المائلة. لا تتركوا الروبوت وحده قرب الأدراج أو الأطفال الصغار.
- تحتاج المحادثة الطبيعية إلى إنترنت. من دونه تعمل الطلبات والأسئلة البسيطة فقط.
- تحتاج ميزة «اتبعني» إلى أن يحمل النادل علامة.

**المخطط له:** تجربة ميدانية كاملة في مطعم حقيقي، و«اتبعني» من دون علامة، وقاعدة شحن يصل إليها وحده، وعرض نسبة البطارية للمدير، وحساسات إضافية حول الهيكل، والدفع من شاشة الروبوت، وتوزيع الطلبات على أكثر من روبوت.

## الفريق

فريق **OPALS**، جامعة دمشق، بإشراف نادي **HMK** للذكاء الاصطناعي والروبوتات.

- **إسراء زياد خلف**، هندسة التحكم
- **دعاء عبد الله بوشي**، الحواسيب والأتمتة

*لماذا هذا الاسم؟* الأوبالايت حجر من صنع الإنسان يشبه الأوبال الطبيعي، كما أن هذا الروبوت من صنع الإنسان ويحاكي النادل البشري.

بُني باستخدام [Flask](https://flask.palletsprojects.com) و [OpenCV](https://opencv.org) و [faster-whisper](https://github.com/SYSTRAN/faster-whisper) و [Piper](https://github.com/OHF-Voice/piper1-gpl) و [edge-tts](https://github.com/rany2/edge-tts) و [Gemini API](https://ai.google.dev) و [Arduino-ESP32](https://github.com/espressif/arduino-esp32). وطُوّر بمساعدة Claude من Anthropic.

</div>
