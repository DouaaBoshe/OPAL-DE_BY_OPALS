/*
  ESP32 robot drive receiver for Smart Restaurant.

  The laptop server sends:   GET http://<esp32-ip>/move?dir=forward&speed=160
      dir   = forward | back | left | right | stop
      speed = 0..255

  Written for an L298N (or similar) dual motor driver. Change the pins to
  match your wiring. Put the IP that the Serial Monitor prints into
  ROBOT_URL in config.py, e.g. ROBOT_URL = "http://192.168.1.60"

  Safety: if no command arrives for 1.5 s, the motors stop.
*/
#include <WiFi.h>
#include <WebServer.h>

const char* WIFI_SSID = "YOUR_WIFI";
const char* WIFI_PASS = "YOUR_PASSWORD";

// Left motor
const int L_IN1 = 26, L_IN2 = 27, L_EN = 14;
// Right motor
const int R_IN1 = 25, R_IN2 = 33, R_EN = 32;

WebServer server(80);
unsigned long lastCommand = 0;

void motor(int in1, int in2, int en, int speed) {   // speed: -255..255
  digitalWrite(in1, speed > 0);
  digitalWrite(in2, speed < 0);
  analogWrite(en, abs(speed));
}

void drive(int left, int right) {
  motor(L_IN1, L_IN2, L_EN, left);
  motor(R_IN1, R_IN2, R_EN, right);
}

void handleMove() {
  String dir = server.arg("dir");
  int speed = server.hasArg("speed") ? server.arg("speed").toInt() : 150;
  speed = constrain(speed, 0, 255);

  if (dir == "forward")      drive(speed, speed);
  else if (dir == "back")    drive(-speed, -speed);
  else if (dir == "left")    drive(-speed, speed);    // turn on the spot
  else if (dir == "right")   drive(speed, -speed);
  else                       drive(0, 0);

  lastCommand = millis();
  server.sendHeader("Access-Control-Allow-Origin", "*");
  server.send(200, "text/plain", "ok " + dir);
}

void setup() {
  Serial.begin(115200);
  int pins[] = {L_IN1, L_IN2, L_EN, R_IN1, R_IN2, R_EN};
  for (int p : pins) pinMode(p, OUTPUT);
  drive(0, 0);

  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting");
  while (WiFi.status() != WL_CONNECTED) { delay(400); Serial.print("."); }
  Serial.println();
  Serial.print("Robot ready at: http://");
  Serial.println(WiFi.localIP());

  server.on("/move", handleMove);
  server.on("/", []() { server.send(200, "text/plain", "Smart Restaurant robot OK"); });
  server.begin();
}

void loop() {
  server.handleClient();
  if (millis() - lastCommand > 1500) drive(0, 0);   // lost connection -> stop
}
