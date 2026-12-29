// =====================================================================
//  Mecanum robot - team firmware + the changes needed for Smart Restaurant
//  Lines marked  // NEW  or  // FIX  are the only changes. Everything else is the team's code.
//
//  How it connects:
//    The robot makes its own Wi-Fi "Mecanum_Robot_Pro" (password 12345678), address 192.168.4.1
//    Connect the LAPTOP and the ROBOT PHONE to this Wi-Fi.
//    The laptop server sends:  http://192.168.4.1/?State=F&Speed=170&W=1
//       State: F B L R FL FR BL BR CW CCW (move)  S (stop)  A (auto drive)  H (buzzer on)
//       Speed: 80..255 (optional, default 220)                                   // NEW
//       W=1  : safety - stop by itself if no new command for 1.5 s               // NEW
//    And reads:  http://192.168.4.1/status  ->  {"dist":45,"action":"F","auto":0}   // NEW
//
//  Board: ESP32-S3 (GPIO 1-12 are used for the motors - on a classic ESP32 these pins are not allowed)
// =====================================================================
#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>

const char* ssid = "Mecanum_Robot_Pro";
const char* password = "12345678";
WebServer server(80);

// أرجل المحركات
int R_ENA = 1;  int R_IN1 = 2;  int R_IN2 = 3;  // يمين امامي
int R_ENB = 4;  int R_IN3 = 5;  int R_IN4 = 6;  // يمين خلفي
int L_ENA = 7;  int L_IN1 = 8;  int L_IN2 = 9;  // يسار امامي
int L_ENB = 10; int L_IN3 = 11; int L_IN4 = 12; // يسار خلفي

// أرجل الحساس والزامور
int TRIG_PIN   = 16;
int ECHO_PIN   = 21;
int BUZZER_PIN = 15;

// ==========================================
// 1) معايرة سرعة كل محرك
// ==========================================
float scaleLF = 0.82; // يسار أمامي
float scaleRF = 1.00; // يمين أمامي
float scaleLB = 1.00; // يسار خلفي
float scaleRB = 1.00; // يمين خلفي

// ==========================================
// 2) عكس اتجاه المحركات (حسب التعديل الأخير الناجح)
// ==========================================
bool invLF = true;
bool invRF = true;
bool invLB = false;
bool invRB = false;

bool autoMode = false;
String currentAction = "S"; // لحفظ آخر أمر حركة يدوية
const int SAFE_DIST = 20;   // المسافة القصيرة للوقوف وتجنب العوائق (بالسنتيمتر)

bool watchdog = false;            // NEW: command came from the laptop -> stop if the laptop goes silent
unsigned long lastCmdMs = 0;      // NEW
long lastDist = 100;              // NEW: last measured distance, for /status

void moveMotorRaw(int ena, int in1, int in2, int signedSpeed, bool invertDir, float scale) {
    float scaled = signedSpeed * scale;
    int cmd = constrain((int)round(scaled), -255, 255);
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

void drive(int lf, int rf, int lb, int rb) {
    moveMotorRaw(L_ENA, L_IN1, L_IN2, lf, invLF, scaleLF);
    moveMotorRaw(R_ENB, R_IN3, R_IN4, rf, invRF, scaleRF);
    moveMotorRaw(L_ENB, L_IN3, L_IN4, lb, invLB, scaleLB);
    moveMotorRaw(R_ENA, R_IN1, R_IN2, rb, invRB, scaleRB);
}

long getDistance() {
    digitalWrite(TRIG_PIN, LOW); delayMicroseconds(2);
    digitalWrite(TRIG_PIN, HIGH); delayMicroseconds(10);
    digitalWrite(TRIG_PIN, LOW);
    long duration = pulseIn(ECHO_PIN, HIGH, 25000);
    if (duration == 0) { lastDist = 100; return 100; } // لا يوجد عائق قريب
    lastDist = duration * 0.034 / 2;                    // NEW: remember it for /status
    return lastDist;
}

bool isForward(const String& a) {                       // NEW helper
    return a == "F" || a == "FL" || a == "FR";
}

void handleCommand() {
    if (server.hasArg("State")) {
        String action = server.arg("State");
        int s = 220;
        if (server.hasArg("Speed")) s = constrain(server.arg("Speed").toInt(), 80, 255);   // NEW
        watchdog = server.hasArg("W");                                                      // NEW
        lastCmdMs = millis();                                                               // NEW
        Serial.printf("[cmd] State=%s Speed=%d from %s\n", action.c_str(), s,
                      server.client().remoteIP().toString().c_str());                     // DEBUG

        if (action == "A") {
            autoMode = true;
            currentAction = "A";
        }
        else if (action == "S") {
            autoMode = false;
            currentAction = "S";
            drive(0, 0, 0, 0);
            digitalWrite(BUZZER_PIN, LOW);
        }
        else if (action == "H") {
            digitalWrite(BUZZER_PIN, HIGH);
        }
        else {
            autoMode = false;
            currentAction = action;
            digitalWrite(BUZZER_PIN, LOW);

            // فحص المسافة قبل تنفيذ أي حركة للأمام
            long dist = getDistance();
            if (isForward(action) && dist <= SAFE_DIST) {          // FIX: the || was missing
                Serial.printf("[cmd] blocked - obstacle %ld cm\n", dist);              // DEBUG
                drive(0, 0, 0, 0);
                currentAction = "S";
            } else {
                if (action == "F")       drive(s, s, s, s);
                else if (action == "B")  drive(-s, -s, -s, -s);
                else if (action == "L")  drive(-s, s, s, -s);
                else if (action == "R")  drive(s, -s, -s, s);
                else if (action == "FL") drive(0, s, s, 0);
                else if (action == "FR") drive(s, 0, 0, s);
                else if (action == "BL") drive(-s, 0, 0, -s);
                else if (action == "BR") drive(0, -s, -s, 0);
                else if (action == "CW") drive(s, -s, s, -s);
                else if (action == "CCW")drive(-s, s, -s, s);
            }
        }
    }
    server.sendHeader("Access-Control-Allow-Origin", "*");      // NEW
    server.send(200, "text/plain", "OK");
}

void handleStatus() {                                           // NEW: the dashboard shows the obstacle distance
    String json = "{\"dist\":" + String(lastDist) + ",\"action\":\"" + currentAction +
                  "\",\"auto\":" + String(autoMode ? 1 : 0) + "}";
    server.sendHeader("Access-Control-Allow-Origin", "*");
    server.send(200, "application/json", json);
}

void setup() {
    int pins[] = {7, 8, 9, 10, 11, 12, 1, 2, 3, 4, 5, 6, TRIG_PIN, BUZZER_PIN};
    for (int i = 0; i < 14; i++) pinMode(pins[i], OUTPUT);
    pinMode(ECHO_PIN, INPUT);

    Serial.begin(115200);

    WiFi.mode(WIFI_AP); // وضع نقطة وصول فقط (أخف وأسرع بعد حذف القفاز)
    WiFi.softAP(ssid, password, 1, 0, 8);   // NEW: up to 8 devices (laptop, robot phone, kitchen, admin...)
    WiFi.setSleep(false);

    server.on("/", handleCommand);
    server.on("/status", handleStatus);     // NEW
    server.begin();

    delay(300);                                                             // DEBUG
    Serial.println();
    Serial.println("=== Robot ready ===");
    Serial.print("Wi-Fi name: "); Serial.println(ssid);
    Serial.print("Robot address: http://"); Serial.println(WiFi.softAPIP());
    Serial.println("Test from the laptop browser: http://192.168.4.1/?State=F");
}

unsigned long lastInfoMs = 0;                                               // DEBUG
void loop() {
    server.handleClient();

    if (millis() - lastInfoMs > 5000) {                                     // DEBUG: every 5 s
        lastInfoMs = millis();
        Serial.printf("[wifi] devices connected: %d  | sensor: %ld cm\n",
                      WiFi.softAPgetStationNum(), getDistance());
    }

    // NEW: safety - the laptop stopped sending commands (Wi-Fi lost, server closed) -> stop
    if (watchdog && !autoMode && currentAction != "S" && millis() - lastCmdMs > 1500) {
        drive(0, 0, 0, 0);
        currentAction = "S";
    }

    // 1. حماية الوضع اليدوي: إيقاف السيارة إذا اقتربت من عائق أثناء التقدم للأمام
    if (!autoMode && isForward(currentAction)) {                   // FIX: the || was missing
        if (getDistance() <= SAFE_DIST) {
            drive(0, 0, 0, 0);
            currentAction = "S";
            // تنبيه صوتي قصير عند الوقوف التلقائي
            digitalWrite(BUZZER_PIN, HIGH); delay(100); digitalWrite(BUZZER_PIN, LOW);
        }
    }

    // 2. الوضع التلقائي (بدون سيرفو - الالتفاف بجسم السيارة)
    if (autoMode) {
        long dist = getDistance();
        if (dist > SAFE_DIST) {
            drive(170, 170, 170, 170); // تقدم للأمام
        } else {
            // توقف وتراجع قليلاً لإعطاء مساحة للدوران
            drive(0, 0, 0, 0); delay(100);
            drive(-170, -170, -170, -170); delay(200);
            drive(0, 0, 0, 0); delay(100);

            // الالتفات لليمين وقياس المسافة
            drive(200, -200, 200, -200); delay(300);
            drive(0, 0, 0, 0); delay(150);
            long rightDist = getDistance();

            // الالتفات لليسار (ضعف الوقت لتجاوز المنتصف والوصول لليسار) وقياس المسافة
            drive(-200, 200, -200, 200); delay(600);
            drive(0, 0, 0, 0); delay(150);
            long leftDist = getDistance();

            // مقارنة المسافتين واختيار الجهة الأوسع
            if (rightDist > leftDist) {
                // العودة لجهة اليمين لأنها أوسع
                drive(200, -200, 200, -200); delay(600);
                drive(0, 0, 0, 0); delay(100);
            }
            // إذا كان اليسار أوسع، السيارة أصلاً متجهة لليسار فستكمل للأمام مباشرة
        }
    }
}
