/*
 * ============================================================================
 * AccidentGuard - ESP32 Hardware Firmware
 * Accident Avoidance System with Crash Detection and GPS Notification
 * ============================================================================
 * 
 * Target Hardware:
 *   - ESP32 Dev Module (NodeMCU-32S / ESP32-WROOM-32)
 *   - Ultrasonic Sensor: HC-SR04 (Distance Measurement)
 *   - Accelerometer / Gyro: MPU6050 / ADXL345 (Impact Force & Vibration)
 *   - GPS Module: NEO-6M / GT-U7 (Live Latitude & Longitude)
 *   - Buzzer: Active 5V Buzzer (Audible Warning)
 *   - LEDs: Green (Safe), Yellow (Warning), Red (Danger/Crash)
 *
 * REST API Backend:
 *   - FastAPI Backend running at: http://<SERVER_IP>:8000/
 *   - Telemetry Ingestion: POST /api/vehicles/{vehicle_id}/sensors
 *   - Crash Trigger: POST /api/accidents/report
 * ============================================================================
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <Wire.h>
#include <esp_system.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <TinyGPSPlus.h>
#include <HardwareSerial.h>

// ==================== CONFIGURATION ====================
// Wi-Fi Credentials
const char* WIFI_SSID = "YOUR_WIFI_SSID";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";

// FastAPI Server URL (Replace with your computer's local IP on the same Wi-Fi, e.g. 192.168.1.100)
const char* SERVER_BASE_URL = "http://192.168.1.100:8000";
const char* API_BEARER_TOKEN = "CONFIGURE_USER_ACCESS_TOKEN";
const int VEHICLE_ID = 1;
const unsigned long GPS_FIX_MAX_AGE_MS = 5000;

// Thresholds
constexpr float CRASH_G_THRESHOLD = 4.0;      // Impact force in Gs that triggers accident
const float DANGER_DISTANCE_CM = 30.0;    // Danger distance in cm
const float WARNING_DISTANCE_CM = 80.0;   // Warning distance in cm

// ==================== PIN DEFINITIONS ====================
// Ultrasonic HC-SR04
#define TRIG_PIN 5
#define ECHO_PIN 18

// Buzzer and LEDs
#define BUZZER_PIN 25
#define LED_GREEN 26
#define LED_YELLOW 27
#define LED_RED 14

// GPS Serial Pins (Serial2 on ESP32)
#define GPS_RX_PIN 16
#define GPS_TX_PIN 17

// ==================== OBJECTS & GLOBALS ====================
TinyGPSPlus gps;
HardwareSerial gpsSerial(2);

unsigned long lastTelemetryTime = 0;
const unsigned long TELEMETRY_INTERVAL_MS = 2000; // Send telemetry every 2 seconds

// +/-8 g, AFS_SEL=2. Trigger level requires controlled calibration.
constexpr uint8_t ACCEL_RANGE = 2;
constexpr float COUNTS_PER_G = 16384.0f / (1 << ACCEL_RANGE);
static_assert(CRASH_G_THRESHOLD < (2 << ACCEL_RANGE), "Select a wider accelerometer range");
bool mpuReady = false;
bool impactLatched = false;
unsigned long lastHighImpact = 0;
unsigned long lastSensorInit = 0;

// Only the network worker owns HTTP. The sensor loop enqueues immutable snapshots.
struct Upload {
  char body[384];
  char requestId[33];
  uint32_t sampledAt;
  uint32_t nextAttempt;
  uint8_t attempts;
};
QueueHandle_t emergencies;
QueueHandle_t telemetry;
void networkWorker(void *);
bool configureMpu();
bool queueCrash(float impact);
bool postUpload(const Upload &upload, bool crash);

// MPU6050 I2C Address
const int MPU_ADDR = 0x68;

void setup() {
  Serial.begin(115200);
  delay(1000);
  Serial.println("\n[AccidentGuard] System Initializing...");

  // Pin modes
  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(LED_GREEN, OUTPUT);
  pinMode(LED_YELLOW, OUTPUT);
  pinMode(LED_RED, OUTPUT);

  digitalWrite(LED_GREEN, LOW);
  digitalWrite(LED_YELLOW, HIGH);

  // Initialize I2C for MPU6050
  Wire.begin(21, 22);
  mpuReady = configureMpu();

  // Initialize GPS Serial
  gpsSerial.begin(9600, SERIAL_8N1, GPS_RX_PIN, GPS_TX_PIN);
  Serial.println("[AccidentGuard] GPS Module Initialized.");

  // Connect to Wi-Fi
  emergencies = xQueueCreate(4, sizeof(Upload));
  telemetry = xQueueCreate(1, sizeof(Upload));
  connectToWiFi();
  if (!emergencies || !telemetry ||
      xTaskCreate(networkWorker, "uploads", 12288, nullptr, 1, nullptr) != pdPASS) {
    Serial.println("[ERROR] Emergency transport unavailable");
    emergencies = nullptr;
    telemetry = nullptr;
  }
}

void loop() {
  // 1. Process GPS Data
  while (gpsSerial.available() > 0) {
    gps.encode(gpsSerial.read());
  }

  // 2. Read Ultrasonic Distance
  float distanceCm = readUltrasonicDistance();

  // 3. Read Accelerometer Data (Impact / G-Force)
  float impactG = NAN;
  float gyroscopeRadS = NAN;
  if (!mpuReady && millis() - lastSensorInit >= 2000) {
    lastSensorInit = millis();
    mpuReady = configureMpu();
  }
  bool mpuReadingValid = mpuReady && readMPU6050Sensors(impactG, gyroscopeRadS);
  if (!mpuReadingValid) mpuReady = false;
  updateSafetyIndicators(distanceCm, impactG);

  if (mpuReadingValid && impactG >= CRASH_G_THRESHOLD) {
    lastHighImpact = millis();
    if (!impactLatched) {
      impactLatched = queueCrash(impactG);
      Serial.println(impactLatched ? "[SOS] Queued, awaiting server" : "[ERROR] SOS queue full or unavailable");
    }
  } else if (mpuReadingValid && impactG < 1.5f && millis() - lastHighImpact > 10000) {
    impactLatched = false;
  }

  // 6. Periodic Telemetry Upload to FastAPI
  if (millis() - lastTelemetryTime >= TELEMETRY_INTERVAL_MS) {
    lastTelemetryTime = millis();
    if (mpuReadingValid && isfinite(distanceCm)) {
      sendTelemetry(distanceCm, impactG, gyroscopeRadS);
    }
  }

  delay(50);
}

// ==================== HELPER FUNCTIONS ====================

void connectToWiFi() {
  Serial.printf("[WiFi] Connecting to %s", WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  WiFi.setAutoReconnect(true);
}

bool configureMpu() {
  const uint8_t registers[] = {0x6B, 0x1C, 0x1B};
  const uint8_t values[] = {0, uint8_t(ACCEL_RANGE << 3), 0};
  for (int i = 0; i < 3; ++i) {
    Wire.beginTransmission(MPU_ADDR);
    Wire.write(registers[i]);
    Wire.write(values[i]);
    if (Wire.endTransmission(true) != 0) return false;
    Wire.beginTransmission(MPU_ADDR);
    Wire.write(registers[i]);
    if (Wire.endTransmission(false) != 0 ||
        Wire.requestFrom(MPU_ADDR, 1, true) != 1 || Wire.read() != values[i]) return false;
  }
  return true;
}

float readUltrasonicDistance() {
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);

  long duration = pulseIn(ECHO_PIN, HIGH, 30000); // 30ms timeout (~5m)
  if (duration == 0) return NAN;
  float distance = (duration * 0.0343) / 2.0;
  return distance;
}

bool readMPU6050Sensors(float &impactG, float &gyroscopeRadS) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x3B); // Starting register for Accel data
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(MPU_ADDR, 14, true) != 14) return false;

  uint8_t raw[14];
  for (auto &octet : raw) {
    int value = Wire.read();
    if (value < 0) return false;
    octet = static_cast<uint8_t>(value);
  }
  auto axis = [&](int offset) -> int16_t {
    return static_cast<int16_t>((uint16_t(raw[offset]) << 8) | raw[offset + 1]);
  };
  int16_t AcX = axis(0), AcY = axis(2), AcZ = axis(4);
  int16_t GyX = axis(8), GyY = axis(10), GyZ = axis(12);

  // Sensitivity is derived from the verified ACCEL_CONFIG setting.
  float ax = (float)AcX / COUNTS_PER_G;
  float ay = (float)AcY / COUNTS_PER_G;
  float az = (float)AcZ / COUNTS_PER_G;

  // Vector magnitude
  impactG = sqrt(ax * ax + ay * ay + az * az);
  const float gyroScaleRadS = (PI / 180.0) / 131.0;
  gyroscopeRadS = sqrt((float)GyX * GyX + (float)GyY * GyY + (float)GyZ * GyZ) * gyroScaleRadS;
  return true;
}

void updateSafetyIndicators(float distance, float impactG) {
  if ((isfinite(impactG) && impactG >= CRASH_G_THRESHOLD) ||
      (isfinite(distance) && distance < DANGER_DISTANCE_CM)) {
    // CRITICAL / DANGER
    digitalWrite(LED_RED, HIGH);
    digitalWrite(LED_YELLOW, LOW);
    digitalWrite(LED_GREEN, LOW);
    tone(BUZZER_PIN, 2000, 100);
  } else if (!isfinite(impactG) || !isfinite(distance) || distance < WARNING_DISTANCE_CM) {
    // WARNING
    digitalWrite(LED_RED, LOW);
    digitalWrite(LED_YELLOW, HIGH);
    digitalWrite(LED_GREEN, LOW);
    noTone(BUZZER_PIN);
  } else {
    // SAFE
    digitalWrite(LED_RED, LOW);
    digitalWrite(LED_YELLOW, LOW);
    digitalWrite(LED_GREEN, HIGH);
    noTone(BUZZER_PIN);
  }
}

bool hasFreshGpsFix() {
  return gps.location.isValid() && gps.location.age() <= GPS_FIX_MAX_AGE_MS;
}

void addAuthHeader(HTTPClient &http) {
  http.addHeader("Authorization", String("Bearer ") + API_BEARER_TOKEN);
}

void sendTelemetry(float distance, float impactG, float gyroscopeRadS) {
  if (!telemetry || WiFi.status() != WL_CONNECTED) return;
  Upload upload{};
  upload.sampledAt = millis();
  StaticJsonDocument<384> doc;
  doc["distance"] = distance;
  doc["impact_g"] = impactG;
  doc["gyroscope_rad_s"] = gyroscopeRadS;
  if (hasFreshGpsFix()) {
    doc["latitude"] = gps.location.lat();
    doc["longitude"] = gps.location.lng();
    if (gps.speed.isValid() && gps.speed.age() <= GPS_FIX_MAX_AGE_MS)
      doc["speed"] = gps.speed.kmph();
  }
  if (doc.overflowed() || measureJson(doc) >= sizeof(upload.body)) return;
  serializeJson(doc, upload.body, sizeof(upload.body));
  xQueueOverwrite(telemetry, &upload);
}

bool queueCrash(float impact) {
  if (!emergencies) return false;
  Upload upload{};
  upload.sampledAt = millis();
  for (int i = 0; i < 4; ++i)
    snprintf(upload.requestId + i * 8, 9, "%08lx", (unsigned long)esp_random());
  StaticJsonDocument<384> doc;
  doc["request_id"] = upload.requestId;
  doc["vehicle_id"] = VEHICLE_ID;
  doc["impact_g"] = impact;
  if (hasFreshGpsFix()) {
    doc["latitude"] = gps.location.lat();
    doc["longitude"] = gps.location.lng();
    doc["location_source"] = "vehicle";
  }
  if (doc.overflowed() || measureJson(doc) >= sizeof(upload.body)) return false;
  serializeJson(doc, upload.body, sizeof(upload.body));
  return xQueueSend(emergencies, &upload, 0) == pdTRUE;
}

bool postUpload(const Upload &upload, bool crash) {
  HTTPClient http;
  String url = String(SERVER_BASE_URL);
  if (crash) url += "/api/accidents/report";
  else url += String("/api/vehicles/") + VEHICLE_ID + "/sensors";
  if (!http.begin(url)) return false;
  http.setConnectTimeout(3000);
  http.setTimeout(6000);
  http.addHeader("Content-Type", "application/json");
  addAuthHeader(http);
  int code = http.POST(String(upload.body));
  bool confirmed = false;
  if (code == 200 || code == 201) {
    StaticJsonDocument<256> filter;
    filter["success"] = true;
    filter["data"]["vehicle_id"] = true;
    filter["data"]["id"] = true;
    filter["data"]["request_id"] = true;
    StaticJsonDocument<512> ack;
    if (!deserializeJson(ack, http.getString(), DeserializationOption::Filter(filter))) {
      confirmed = ack["success"].is<bool>() && ack["success"].as<bool>() &&
                  ack["data"]["id"].as<long>() > 0 &&
                  ack["data"]["vehicle_id"].as<int>() == VEHICLE_ID &&
                  (!crash || strcmp(ack["data"]["request_id"] | "", upload.requestId) == 0);
    }
  }
  http.end();
  return confirmed;
}

void networkWorker(void *) {
  uint32_t reconnectAt = 0;
  // Four retry slots in addition to the four-element producer queue. Never drop
  // an older unacknowledged item to make space for a new one.
  Upload pending[4]{};
  uint8_t cursor = 0;
  for (;;) {
    if (WiFi.status() != WL_CONNECTED) {
      if ((int32_t)(millis() - reconnectAt) >= 0) {
        WiFi.reconnect();
        reconnectAt = millis() + 10000;
      }
      vTaskDelay(pdMS_TO_TICKS(500));
      continue;
    }
    bool attempted = false;
    for (int i = 0; i < 4; ++i) {
      Upload &incident = pending[cursor];
      cursor = (cursor + 1) % 4;
      if (!incident.requestId[0]) {
        if (xQueueReceive(emergencies, &incident, 0) != pdTRUE) continue;
        incident.nextAttempt = millis();
      }
      if ((int32_t)(millis() - incident.nextAttempt) < 0) continue;
      attempted = true;
      if (postUpload(incident, true)) {
        incident = Upload{};
        Serial.println("[SOS] Server confirmed incident record");
      } else {
        // Cap each burst at six attempts. Keep the same ID during cooldown.
        incident.nextAttempt = millis() + (1000UL << incident.attempts);
        if (++incident.attempts >= 6) {
          incident.attempts = 0;
          incident.nextAttempt = millis() + 60000UL;
          Serial.println("[SOS] Unconfirmed. Retained in RAM for retry.");
        }
      }
      break;
    }
    if (!attempted) {
      Upload sample{};
      if (xQueueReceive(telemetry, &sample, pdMS_TO_TICKS(100)) == pdTRUE &&
          millis() - sample.sampledAt < TELEMETRY_INTERVAL_MS &&
          !postUpload(sample, false)) {
        Serial.println("[Telemetry] Server acknowledgement missing");
      }
    }
    vTaskDelay(1);
  }
}
