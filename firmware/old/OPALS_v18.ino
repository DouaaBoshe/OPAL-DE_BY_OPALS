// =====================================================================
//  OPALS - team firmware (pins, scales and directions are the team's, unchanged)
//  + what the Smart Restaurant dashboard needs. Every added line is marked // NEW
//
//  Commands:  http://192.168.4.1/?State=F|B|L|R|FL|FR|BL|BR|CW|CCW|S|A|H
//     &Speed=80..255  (NEW, optional - without it the team's MANUAL_SPEED 220 is used)
//     &W=1            (NEW, optional - safety: stop by itself if no new command for 1.5 s,
//                      so the robot never drives away if the laptop / Wi-Fi drops)
//  Status:    http://<robot>/status -> {"robot":"OPALS","dist":45,"action":"F","auto":0,"ip":"...","wifi":"home"} (NEW)
//  Wi-Fi (NEW): joins HOME_SSID (router / phone hotspot, has internet). 1 beep = joined.
//               Can't join in 15 s -> its own Wi-Fi "Mecanum_Robot_Pro" at 192.168.4.1. 2 beeps.
//  Board: ESP32-S3
// =====================================================================
#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>                                         // NEW: robot is also "opals-robot.local"

// إعدادات شبكة الواي فاي
// NEW: ===== the Wi-Fi WITH internet (restaurant router or a phone hotspot) =====
// The robot joins it, so laptop + robot phone + robot are on ONE network that has internet (for Gemini).
// The laptop finds the robot by itself (ROBOT_URL = "auto" in config.py).
// Leave HOME_SSID empty "" to always use the robot's own Wi-Fi like before.
const char* HOME_SSID     = "YOUR_WIFI_NAME";      // <-- write the Wi-Fi / hotspot name
const char* HOME_PASSWORD = "YOUR_WIFI_PASSWORD";  // <-- and its password (2.4 GHz network!)

// The robot's own Wi-Fi - used only if it can't join the Wi-Fi above within 15 seconds
const char* ssid     = "Mecanum_Robot_Pro";
const char* password = "12345678";
bool onHomeWifi = false;                                     // NEW
WebServer server(80);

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
const int SAFE_DIST    = 20;

bool autoMode = false;
String currentAction = "S";

bool watchdog = false;           // NEW: command came with W=1 -> stop if the dashboard goes silent
unsigned long lastCmdMs = 0;     // NEW
long lastDist = 100;             // NEW: last distance reading, for /status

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

void drive(int lf, int rf, int lb, int rb) {
    float vLF = lf * scaleLF;
    float vRF = rf * scaleRF;
    float vLB = lb * scaleLB;
    float vRB = rb * scaleRB;

    float maxVal = max(max(fabs(vLF), fabs(vRF)), max(fabs(vLB), fabs(vRB)));
    if (maxVal > 255.0) {
        float norm = 255.0 / maxVal;
        vLF *= norm;
        vRF *= norm;
        vLB *= norm;
        vRB *= norm;
    }

    applyMotor(L_ENA, L_IN1, L_IN2, (int)round(vLF), invLF); // يسار أمامي (1,2,3)
    applyMotor(R_ENB, R_IN3, R_IN4, (int)round(vRF), invRF); // يمين أمامي (10,11,12)
    applyMotor(L_ENB, L_IN3, L_IN4, (int)round(vLB), invLB); // يسار خلفي (4,5,6)
    applyMotor(R_ENA, R_IN1, R_IN2, (int)round(vRB), invRB); // يمين خلفي (7,8,9)
}

void stopMotors() {
    drive(0, 0, 0, 0);
}

bool isForwardMove(const String& act) {
    return (act == "F"  || act == "FL"  || act == "FR");
}

long getDistance() {
    digitalWrite(TRIG_PIN, LOW);
    delayMicroseconds(2);
    digitalWrite(TRIG_PIN, HIGH);
    delayMicroseconds(10);
    digitalWrite(TRIG_PIN, LOW);

    long duration = pulseIn(ECHO_PIN, HIGH, 25000);
    if (duration == 0) { lastDist = 100; return 100; }
    lastDist = (long)(duration * 0.034 / 2);     // NEW: remember it for /status
    return lastDist;
}

void handleCommand() {
    if (server.hasArg("State")) {
        String action = server.arg("State");
        int s = MANUAL_SPEED;
        if (server.hasArg("Speed")) s = constrain(server.arg("Speed").toInt(), 80, 255);   // NEW
        watchdog = server.hasArg("W");                                                      // NEW
        lastCmdMs = millis();                                                               // NEW

        if (action == "A") {
            autoMode = true;
            currentAction = "A";
        }
        else if (action == "S") {
            autoMode = false;
            currentAction = "S";
            stopMotors();
            digitalWrite(BUZZER_PIN, LOW);
        }
        else if (action == "H") {
            digitalWrite(BUZZER_PIN, HIGH);
        }
        else {
            autoMode = false;
            currentAction = action;
            digitalWrite(BUZZER_PIN, LOW);

            if (isForwardMove(action) && getDistance() <= SAFE_DIST) {
                stopMotors();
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
    server.sendHeader("Access-Control-Allow-Origin", "*");   // NEW
    server.send(200, "text/plain", "OK");
}

void handleStatus() {                                        // NEW: dashboard shows obstacle + action
    String ip = onHomeWifi ? WiFi.localIP().toString() : WiFi.softAPIP().toString();
    String json = "{\"robot\":\"OPALS\",\"dist\":" + String(lastDist) + ",\"action\":\"" + currentAction +
                  "\",\"auto\":" + String(autoMode ? 1 : 0) + ",\"ip\":\"" + ip +
                  "\",\"wifi\":\"" + String(onHomeWifi ? "home" : "own") + "\"}";
    server.sendHeader("Access-Control-Allow-Origin", "*");
    server.send(200, "application/json", json);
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
    stopMotors();

    // Serial.begin(115200); // موقّف لتجنب التعارض مع البنين 1 و 3

    // NEW: 1) try the Wi-Fi with internet for 15 s  2) otherwise make our own Wi-Fi like before
    if (strlen(HOME_SSID) > 0 && String(HOME_SSID) != "YOUR_WIFI_NAME") {
        WiFi.mode(WIFI_STA);
        WiFi.setHostname("opals-robot");
        WiFi.begin(HOME_SSID, HOME_PASSWORD);
        unsigned long t0 = millis();
        while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) {
            digitalWrite(BUZZER_PIN, (millis() / 500) % 2);   // short beeps while connecting
            delay(100);
        }
        digitalWrite(BUZZER_PIN, LOW);
        onHomeWifi = (WiFi.status() == WL_CONNECTED);
    }
    if (onHomeWifi) {
        MDNS.begin("opals-robot");
        digitalWrite(BUZZER_PIN, HIGH); delay(150); digitalWrite(BUZZER_PIN, LOW);   // 1 beep = joined the Wi-Fi
    } else {
        WiFi.disconnect(true);
        WiFi.mode(WIFI_AP);
        WiFi.softAP(ssid, password, 1, 0, 8);   // up to 8 devices (laptop, robot phone, kitchen, admin)
        for (int i = 0; i < 2; i++) {                                               // 2 beeps = own Wi-Fi
            digitalWrite(BUZZER_PIN, HIGH); delay(150); digitalWrite(BUZZER_PIN, LOW); delay(150);
        }
    }
    WiFi.setSleep(false);

    server.on("/", handleCommand);
    server.on("/status", handleStatus);      // NEW
    server.begin();
}

void loop() {
    server.handleClient();

    // NEW: lost the home Wi-Fi -> stop and reconnect
    static unsigned long lastWifiCheck = 0;
    if (onHomeWifi && millis() - lastWifiCheck > 3000) {
        lastWifiCheck = millis();
        if (WiFi.status() != WL_CONNECTED) { stopMotors(); currentAction = "S"; WiFi.reconnect(); }
    }

    // NEW: safety - the dashboard stopped sending (Wi-Fi lost, laptop closed) -> stop
    if (watchdog && !autoMode && currentAction != "S" && millis() - lastCmdMs > 1500) {
        stopMotors();
        currentAction = "S";
    }
    static unsigned long lastDistMs = 0;     // NEW: keep /status fresh even when standing still
    if (!autoMode && millis() - lastDistMs > 300) { lastDistMs = millis(); getDistance(); }

    if (!autoMode && isForwardMove(currentAction)) {
        if (getDistance() <= SAFE_DIST) {
            stopMotors();
            currentAction = "S";
            digitalWrite(BUZZER_PIN, HIGH);
            delay(100);
            digitalWrite(BUZZER_PIN, LOW);
        }
    }

    if (autoMode) {
        long dist = getDistance();
        if (dist > SAFE_DIST) {
            drive(AUTO_SPEED, AUTO_SPEED, AUTO_SPEED, AUTO_SPEED);
        } else {
            stopMotors(); delay(100);
            drive(-AUTO_SPEED, -AUTO_SPEED, -AUTO_SPEED, -AUTO_SPEED); delay(200);
            stopMotors(); delay(100);

            drive(TURN_SPEED, -TURN_SPEED, TURN_SPEED, -TURN_SPEED); delay(300);
            stopMotors(); delay(150);
            long rightDist = getDistance();

            drive(-TURN_SPEED, TURN_SPEED, -TURN_SPEED, TURN_SPEED); delay(600);
            stopMotors(); delay(150);
            long leftDist = getDistance();

            if (rightDist > leftDist) {
                drive(TURN_SPEED, -TURN_SPEED, TURN_SPEED, -TURN_SPEED); delay(600);
                stopMotors(); delay(100);
            }
        }
    }
}