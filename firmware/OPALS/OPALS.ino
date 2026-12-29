// =====================================================================
//  OPALS v20 - كود السيارة (جديد v20: بتوقف قبل أي شي بـ 10 سم مهما كانت سرعتها)
//  الأرجل، المعايرة، واتجاهات المحركات = نفس كود الفريق بالضبط، ما تغير فيها شي.
//  قبل الرفع: اكتبوا اسم شبكتكم وكلمة السر بـ HOME_SSID و HOME_PASSWORD.
//
//  الجديد:
//   1) إقلاع ناعم: السرعة بتطلع بالتدريج، فما بيهبط الجهد وما بيعيد الـESP32 تشغيل حاله
//   2) الواي فاي بيصلّح حاله: بتوقف السيارة، وبترجع تتصل لحالها. إذا طوّلت بتفتح شبكتها الخاصة وبتضل تجرّب
//   3) أمر V للقيادة الناعمة مع الـPID (قدام + جنب + دوران سوا)، عن طريق UDP ليكون سريع
//   4) حساس المسافة بيقرا كل 60 ملي ثانية وبياخد الوسط من 3 قراءات، فما بيوقف عالفاضي
//   5) /status بيقول ليش السيارة أعادت تشغيل حالها (rst = "power" يعني هبط الجهد)
//
//  Commands (HTTP):  /?State=F|B|L|R|FL|FR|BL|BR|CW|CCW|S|A|H   &Speed=80..255  &W=1
//                    /?State=V&X=-255..255&Y=-255..255&R=-255..255   X forward, Y right, R clockwise
//                    /?State=LT&On=1|0   white light on the board's RGB LED (if the board has one)
//  Commands (UDP 4210):  "V x y r"  |  "S"      -> answers "D <distance cm> <moving 0/1> <blocked 0/1>"
//  Status:  /status   ->  {"robot":"OPALS","ver":19,"dist":45,...}
//  Board: ESP32-S3
// =====================================================================
#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <WiFiUdp.h>
#include <ESPmDNS.h>

// ===== الشبكة (الهوت سبوت أو الراوتر، 2.4GHz) =====
const char* HOME_SSID     = "YOUR_WIFI_NAME";
const char* HOME_PASSWORD = "YOUR_WIFI_PASSWORD";

// شبكة السيارة الخاصة: بتنفتح بس إذا ما قدرت توصل للشبكة يلي فوق
const char* ssid     = "Mecanum_Robot_Pro";
const char* password = "12345678";

WebServer server(80);
WiFiUDP udp;
const int UDP_PORT = 4210;

// ==========================================
// 1) تعريف الأرجل حسب التوصيل الفعلي
// ==========================================
// دارة اليسار (البنات 1 إلى 6)
const int L_ENA = 1,  L_IN1 = 2,  L_IN2 = 3;  // يسار أمامي
const int L_ENB = 4,  L_IN3 = 5,  L_IN4 = 6;  // يسار خلفي

// دارة اليمين (البنات 7 إلى 12)
const int R_ENA = 7,  R_IN1 = 8,  R_IN2 = 9;  // يمين خلفي
const int R_ENB = 10, R_IN3 = 11, R_IN4 = 12; // يمين أمامي

// الحساس والزامور
const int TRIG_PIN   = 16;
const int ECHO_PIN   = 21;
const int BUZZER_PIN = 15;

// ==========================================
// 2) معايرة السرعة (متساوية لجميع العجلات)
// ==========================================
float scaleLF = 1.00; // يسار أمامي
float scaleRF = 1.00; // يمين أمامي
float scaleLB = 0.82; // يسار خلفي
float scaleRB = 0.82; // يمين خلفي

// ==========================================
// 3) عكس اتجاه دوران كل محرك
// ==========================================
bool invLF = false;
bool invRF = false;
bool invLB = true;
bool invRB = true;

// ==========================================
// إعدادات السرعة والحساس
// ==========================================
const int MANUAL_SPEED = 220;
const int AUTO_SPEED   = 170;
const int TURN_SPEED   = 200;
const int SAFE_DIST    = 10;    // بتوقف قبل أي شي بـ 10 سم (الألتراسونيك أهم من أي أمر)

const float RAMP_UP   = 1100;   // كم بتزيد السرعة بالثانية (أقل = إقلاع أنعم. إذا لسا عم تعيد تشغيل جربوا 600)
const float RAMP_DOWN = 3200;   // كم بتنقص بالثانية (الوقوف أسرع من الإقلاع)
const unsigned long V_TIMEOUT_MS = 450;    // قيادة V: إذا سكت اللابتوب هالمدة، توقف
const unsigned long W_TIMEOUT_MS = 1500;   // الأوامر العادية مع W=1

bool autoMode = false;
String currentAction = "S";
bool watchdog = false;
unsigned long watchMs = W_TIMEOUT_MS;
unsigned long lastCmdMs = 0;
bool blockedNow = false;

// ---------- المحركات: هدف + سرعة حالية بتلحقه بالتدريج ----------
float target[4] = {0, 0, 0, 0};    // LF RF LB RB
float speedNow[4] = {0, 0, 0, 0};
unsigned long lastRampUs = 0;
unsigned long brakeUntil = 0;       // لحد إيمتى بتضل تفرمل بعد عائق

void applyMotor(int ena, int in1, int in2, int cmd, bool invertDir) {
    cmd = constrain(cmd, -255, 255);
    if (invertDir) cmd = -cmd;

    if (cmd > 0) {
        digitalWrite(in1, HIGH);
        digitalWrite(in2, LOW);
        analogWrite(ena, cmd);
    } else if (cmd < 0) {
        digitalWrite(in1, LOW);
        digitalWrite(in2, HIGH);
        analogWrite(ena, -cmd);
    } else {
        digitalWrite(in1, LOW);
        digitalWrite(in2, LOW);
        analogWrite(ena, 0);
    }
}

void writeMotors() {
    applyMotor(L_ENA, L_IN1, L_IN2, (int)round(speedNow[0]), invLF); // يسار أمامي (1,2,3)
    applyMotor(R_ENB, R_IN3, R_IN4, (int)round(speedNow[1]), invRF); // يمين أمامي (10,11,12)
    applyMotor(L_ENB, L_IN3, L_IN4, (int)round(speedNow[2]), invLB); // يسار خلفي (4,5,6)
    applyMotor(R_ENA, R_IN1, R_IN2, (int)round(speedNow[3]), invRB); // يمين خلفي (7,8,9)
}

void drive(int lf, int rf, int lb, int rb) {
    float v[4] = { lf * scaleLF, rf * scaleRF, lb * scaleLB, rb * scaleRB };
    float maxVal = 0;
    for (int i = 0; i < 4; i++) maxVal = max(maxVal, (float)fabs(v[i]));
    if (maxVal > 255.0) for (int i = 0; i < 4; i++) v[i] *= 255.0 / maxVal;
    for (int i = 0; i < 4; i++) target[i] = v[i];
}

// كل كم ملي ثانية: قرّب السرعة الحالية من الهدف بهدوء
void rampMotors() {
    if (brakeUntil) {                                       // لسا عم تفرمل
        if ((long)(millis() - brakeUntil) < 0) return;
        brakeUntil = 0;
    }
    unsigned long nowUs = micros();
    float dt = (nowUs - lastRampUs) / 1e6;
    if (dt < 0.004) return;
    lastRampUs = nowUs;
    if (dt > 0.05) dt = 0.05;
    for (int i = 0; i < 4; i++) {
        float d = target[i] - speedNow[i];
        bool faster = fabs(target[i]) > fabs(speedNow[i]) && target[i] * speedNow[i] >= 0;
        float step = (faster ? RAMP_UP : RAMP_DOWN) * dt;
        // أول ما تقلع: ابدأ من سرعة بتحرّك العجل، مو من الصفر
        if (faster && speedNow[i] == 0 && fabs(target[i]) > 45) speedNow[i] = target[i] > 0 ? 45 : -45;
        if (fabs(d) <= step) speedNow[i] = target[i];
        else speedNow[i] += d > 0 ? step : -step;
    }
    writeMotors();
}

void stopMotors() { drive(0, 0, 0, 0); }                    // وقوف سريع وناعم

void brakeNow() {                                           // وقوف فوري (عائق): فرملة حقيقية 150 ملي ثانية، بعدها المحركات بترتاح
    bool rolling = false;
    for (int i = 0; i < 4; i++) { if (speedNow[i] != 0) rolling = true; target[i] = speedNow[i] = 0; }
    writeMotors();
    if (!rolling) return;
    const int pins[8] = { L_IN1, L_IN2, L_IN3, L_IN4, R_IN1, R_IN2, R_IN3, R_IN4 };
    for (int i = 0; i < 8; i++) digitalWrite(pins[i], HIGH);
    analogWrite(L_ENA, 255); analogWrite(L_ENB, 255); analogWrite(R_ENA, 255); analogWrite(R_ENB, 255);
    brakeUntil = millis() + 150;
}

bool isMoving() { return target[0] != 0 || target[1] != 0 || target[2] != 0 || target[3] != 0; }

bool isForwardMove(const String& act) {
    return (act == "F" || act == "FL" || act == "FR" || act == "VF");
}

// ---------- حساس المسافة ----------
long lastDist = 100;
long distHist[3] = {100, 100, 100};
int distAt = 0;

long readSonar() {
    digitalWrite(TRIG_PIN, LOW);
    delayMicroseconds(2);
    digitalWrite(TRIG_PIN, HIGH);
    delayMicroseconds(10);
    digitalWrite(TRIG_PIN, LOW);
    long duration = pulseIn(ECHO_PIN, HIGH, 15000);         // 15 ملي ثانية = لحد 2.5 متر
    if (duration == 0) return 250;
    return (long)(duration * 0.034 / 2);
}

long median3(long a, long b, long c) { return max(min(a, b), min(max(a, b), c)); }

int lostEcho = 0;
unsigned long cameCloseMs = 0;                              // إيمتى كان الشي على بعد 22-60 سم (يعني قرّب عن جد، مو قراءة غلط)
void updateDistance() {
    long d = readSonar();
    // الحساس بيضيّع الصدى إذا الشي لازق فيه: إذا قرّب بالتدريج وفجأة «ما في شي»، لا تصدّق فوراً
    if (d >= 200 && lastDist <= 15 && lostEcho < 8 && millis() - cameCloseMs < 2000) { lostEcho++; return; }
    lostEcho = 0;
    distHist[distAt] = d;
    distAt = (distAt + 1) % 3;
    lastDist = median3(distHist[0], distHist[1], distHist[2]);
    if (lastDist >= 22 && lastDist <= 60) cameCloseMs = millis();
}

long getDistance() { return lastDist; }

// من أي مسافة لازم تبلّش فرملة لحتى توقف فعلياً قبل SAFE_DIST: كل ما كانت أسرع، بكّير أكتر
long stopAt() {
    float v = (speedNow[0] + speedNow[1] + speedNow[2] + speedNow[3]) / 4.0;
    return SAFE_DIST + 2 + (long)(max(0.0f, v - 55.0f) * 0.07f);
}

// ---------- الأوامر ----------
void setAction(const String& a, bool watch, unsigned long timeout) {
    autoMode = (a == "A");
    currentAction = a;
    watchdog = watch;
    watchMs = timeout;
    lastCmdMs = millis();
}

void driveV(int x, int y, int r) {                          // قدام + يمين + دوران مع عقارب الساعة، سوا
    x = constrain(x, -255, 255); y = constrain(y, -255, 255); r = constrain(r, -255, 255);
    setAction(x > 0 ? "VF" : (x || y || r) ? "V" : "S", true, V_TIMEOUT_MS);
    blockedNow = x > 0 && getDistance() <= stopAt();
    if (blockedNow) x = 0;                                  // في شي قدام: ما تتقدم، بس فيها تلف أو تنزاح
    drive(x + y + r, x - y - r, x - y + r, x + y - r);
    if (blockedNow && !y && !r) brakeNow();
}

void setLight(bool on) {
#ifdef RGB_BUILTIN
    uint8_t v = on ? 255 : 0;
  #if ESP_ARDUINO_VERSION_MAJOR >= 3
    rgbLedWrite(RGB_BUILTIN, v, v, v);
  #else
    neopixelWrite(RGB_BUILTIN, v, v, v);
  #endif
#endif
}

void handleCommand() {
    if (server.hasArg("State")) {
        String action = server.arg("State");
        int s = MANUAL_SPEED;
        if (server.hasArg("Speed")) s = constrain(server.arg("Speed").toInt(), 80, 255);
        bool w = server.hasArg("W");

        if (action == "LT") setLight(server.arg("On") == "1");
        else if (action == "H") digitalWrite(BUZZER_PIN, HIGH);
        else if (action == "V") driveV(server.arg("X").toInt(), server.arg("Y").toInt(), server.arg("R").toInt());
        else if (action == "A") setAction("A", false, 0);
        else if (action == "S") {
            setAction("S", false, 0);
            stopMotors();
            digitalWrite(BUZZER_PIN, LOW);
        }
        else {
            setAction(action, w, W_TIMEOUT_MS);
            digitalWrite(BUZZER_PIN, LOW);
            if (isForwardMove(action) && getDistance() <= stopAt()) {
                brakeNow();
                currentAction = "S";
            } else {
                if      (action == "F")   drive( s,  s,  s,  s);
                else if (action == "B")   drive(-s, -s, -s, -s);
                else if (action == "L")   drive(-s,  s,  s, -s);
                else if (action == "R")   drive( s, -s, -s,  s);
                else if (action == "FL")  drive( 0,  s,  s,  0);
                else if (action == "FR")  drive( s,  0,  0,  s);
                else if (action == "BL")  drive(-s,  0,  0, -s);
                else if (action == "BR")  drive( 0, -s, -s,  0);
                else if (action == "CW")  drive( s, -s,  s, -s);
                else if (action == "CCW") drive(-s,  s, -s,  s);
            }
        }
    }
    server.sendHeader("Access-Control-Allow-Origin", "*");
    server.send(200, "text/plain", "OK");
}

const char* resetReason() {
    switch (esp_reset_reason()) {
        case ESP_RST_POWERON:  return "on";
        case ESP_RST_BROWNOUT: return "power";              // هبط الجهد!
        case ESP_RST_PANIC: case ESP_RST_INT_WDT: case ESP_RST_TASK_WDT: case ESP_RST_WDT: return "crash";
        case ESP_RST_SW:       return "self";
        default:               return "other";
    }
}

bool onHomeWifi = false;

void handleStatus() {
    String ip = onHomeWifi ? WiFi.localIP().toString() : WiFi.softAPIP().toString();
    String json = "{\"robot\":\"OPALS\",\"ver\":20,\"dist\":" + String(lastDist) + ",\"action\":\"" + currentAction +
                  "\",\"auto\":" + String(autoMode ? 1 : 0) + ",\"ip\":\"" + ip +
                  "\",\"wifi\":\"" + String(onHomeWifi ? "home" : "own") + "\",\"udp\":" + String(UDP_PORT) +
                  ",\"rssi\":" + String(onHomeWifi ? WiFi.RSSI() : 0) + ",\"up\":" + String(millis() / 1000) +
                  ",\"rst\":\"" + resetReason() + "\"}";
    server.sendHeader("Access-Control-Allow-Origin", "*");
    server.send(200, "application/json", json);
}

void handleUdp() {
    int n = udp.parsePacket();
    if (n <= 0) return;
    char buf[48];
    while (n > 0) {                                         // خود آخر أمر وصل بس
        int len = udp.read(buf, sizeof(buf) - 1);
        buf[len > 0 ? len : 0] = 0;
        IPAddress from = udp.remoteIP();
        uint16_t port = udp.remotePort();
        n = udp.parsePacket();
        if (n > 0) continue;
        int x = 0, y = 0, r = 0;
        if (buf[0] == 'V' && sscanf(buf + 1, "%d %d %d", &x, &y, &r) == 3) driveV(x, y, r);
        else if (buf[0] == 'S') { setAction("S", false, 0); stopMotors(); }
        udp.beginPacket(from, port);
        udp.printf("D %ld %d %d", lastDist, isMoving() ? 1 : 0, blockedNow ? 1 : 0);
        udp.endPacket();
    }
}

// ---------- الواي فاي: بيتصل، وإذا انقطع بيصلّح حاله ----------
unsigned long wifiLostMs = 0, lastTryMs = 0;
bool ownWifiOn = false;
int beepsLeft = 0;
unsigned long beepMs = 0;

void beep(int times) { beepsLeft = times * 2; beepMs = 0; }

void beepTick() {
    if (beepsLeft <= 0 || millis() - beepMs < 130) return;
    beepMs = millis();
    digitalWrite(BUZZER_PIN, beepsLeft % 2 == 0 ? HIGH : LOW);
    beepsLeft--;
}

void openOwnWifi() {
    if (ownWifiOn) return;
    WiFi.mode(WIFI_AP_STA);                                 // شبكتنا + ضل جرّب الشبكة الأساسية
    WiFi.softAP(ssid, password, 1, 0, 8);
    ownWifiOn = true;
    beep(2);                                                // زمرتين = شبكتها الخاصة
}

void wifiTick() {
    static unsigned long lastCheck = 0;
    if (millis() - lastCheck < 400) return;
    lastCheck = millis();
    bool ok = WiFi.status() == WL_CONNECTED;

    if (ok && !onHomeWifi) {                                // رجعت الشبكة
        onHomeWifi = true;
        wifiLostMs = 0;
        if (ownWifiOn) { WiFi.softAPdisconnect(true); WiFi.mode(WIFI_STA); ownWifiOn = false; }
        WiFi.setSleep(false);
        MDNS.end();
        MDNS.begin("opals-robot");
        udp.stop();
        udp.begin(UDP_PORT);
        beep(1);                                            // زمرة وحدة = اتصلت
        return;
    }
    if (ok) return;

    if (onHomeWifi || wifiLostMs == 0) {                    // هلأ انقطعت: وقّف وابدأ التصليح
        onHomeWifi = false;
        wifiLostMs = lastTryMs = millis();
        stopMotors();
        currentAction = "S";
        autoMode = false;
        WiFi.reconnect();
        return;
    }
    unsigned long lost = millis() - wifiLostMs;
    if (lost > 20000) openOwnWifi();
    if (millis() - lastTryMs > (ownWifiOn ? 15000UL : 5000UL)) {      // محاولة جديدة من الأول
        lastTryMs = millis();
        WiFi.disconnect();
        WiFi.begin(HOME_SSID, HOME_PASSWORD);
    }
    if (lost > 240000UL && WiFi.softAPgetStationNum() == 0) ESP.restart();   // 4 دقايق وما حدا متصل: ابدأ من جديد
}

void setup() {
    int outputPins[] = {
        L_ENA, L_IN1, L_IN2, L_ENB, L_IN3, L_IN4,
        R_ENA, R_IN1, R_IN2, R_ENB, R_IN3, R_IN4,
        TRIG_PIN, BUZZER_PIN
    };
    for (int i = 0; i < 14; i++) {
        pinMode(outputPins[i], OUTPUT);
    }
    pinMode(ECHO_PIN, INPUT);
    brakeNow();

    // Serial.begin(115200); // موقّف لتجنب التعارض مع البنين 1 و 3

    WiFi.persistent(false);
    WiFi.mode(WIFI_STA);
    WiFi.setHostname("opals-robot");
    WiFi.setAutoReconnect(true);
    WiFi.setSleep(false);
    WiFi.begin(HOME_SSID, HOME_PASSWORD);
    wifiLostMs = lastTryMs = millis();

    server.on("/", handleCommand);
    server.on("/status", handleStatus);
    server.begin();
    udp.begin(UDP_PORT);
}

// الوضع التلقائي (A): نفس فكرة الفريق، بس بلا delay حتى يضل يسمع الأوامر
void autoTick() {
    static int step = 0;
    static unsigned long until = 0;
    static long rightDist = 0, leftDist = 0;
    static bool wasAuto = false;
    if (!autoMode) { if (wasAuto) { step = 0; wasAuto = false; } return; }
    if (!wasAuto) { wasAuto = true; step = 0; until = 0; }
    if (step == 0) {
        if (getDistance() > SAFE_DIST + 15) { drive(AUTO_SPEED, AUTO_SPEED, AUTO_SPEED, AUTO_SPEED); return; }
        brakeNow(); step = 1; until = millis() + 100; return;
    }
    if (millis() < until) return;
    switch (step) {
        case 1: drive(-AUTO_SPEED, -AUTO_SPEED, -AUTO_SPEED, -AUTO_SPEED); until = millis() + 250; step = 2; break;
        case 2: stopMotors(); until = millis() + 100; step = 3; break;
        case 3: drive(TURN_SPEED, -TURN_SPEED, TURN_SPEED, -TURN_SPEED); until = millis() + 350; step = 4; break;
        case 4: stopMotors(); until = millis() + 280; step = 5; break;
        case 5: rightDist = getDistance(); drive(-TURN_SPEED, TURN_SPEED, -TURN_SPEED, TURN_SPEED); until = millis() + 650; step = 6; break;
        case 6: stopMotors(); until = millis() + 280; step = 7; break;
        case 7: leftDist = getDistance();
                if (rightDist > leftDist) { drive(TURN_SPEED, -TURN_SPEED, TURN_SPEED, -TURN_SPEED); until = millis() + 650; }
                step = 8; break;
        case 8: stopMotors(); until = millis() + 100; step = 9; break;
        default: step = 0;
    }
}

void loop() {
    server.handleClient();
    handleUdp();
    wifiTick();
    beepTick();

    static unsigned long lastDistMs = 0;
    if (millis() - lastDistMs > 40) { lastDistMs = millis(); updateDistance(); }

    // أمان: سكت اللابتوب (واي فاي، أو تسكّر) -> وقوف
    if (watchdog && !autoMode && currentAction != "S" && millis() - lastCmdMs > watchMs) {
        stopMotors();
        currentAction = "S";
    }

    // عائق قدام وهي ماشية لقدام -> وقوف فوري
    if (!autoMode && isMoving() && isForwardMove(currentAction) && getDistance() <= stopAt()) {
        bool wasV = currentAction == "VF";
        brakeNow();
        blockedNow = true;
        currentAction = "S";
        if (!wasV) beep(1);
    }
    if (getDistance() > stopAt()) blockedNow = false;

    autoTick();
    rampMotors();
}
