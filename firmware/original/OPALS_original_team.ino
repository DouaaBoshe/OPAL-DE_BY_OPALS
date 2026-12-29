#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>

// إعدادات شبكة الواي فاي
const char* ssid     = "Mecanum_Robot_Pro";
const char* password = "12345678";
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
    if (duration == 0) return 100;
    return (long)(duration * 0.034 / 2);
}

void handleCommand() {
    if (server.hasArg("State")) {
        String action = server.arg("State");
        int s = MANUAL_SPEED;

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
    server.send(200, "text/plain", "OK");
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

    WiFi.mode(WIFI_AP);
    WiFi.softAP(ssid, password, 1);
    WiFi.setSleep(false);

    server.on("/", handleCommand);
    server.begin();
}

void loop() {
    server.handleClient();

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