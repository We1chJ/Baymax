#include <Arduino.h>
#include "Seeed_Arduino_mmWave.h"

// Set up serial communication depending on the board type
#ifdef ESP32
#  include <HardwareSerial.h>
HardwareSerial mmWaveSerial(0);
#else
#  define mmWaveSerial Serial1
#endif

SEEED_MR60BHA2 mmWave;

// Every reading goes out over USB as one "key:value" line, e.g.
//   heart_rate:80.00
//   heart_rate_mean:79.50
//   breath_rate:15.00
//   distance:0.62
//   presence:1
//   total_phase:0.12
//   breath_phase:0.30
//   heart_phase:0.25

void setup() {
  Serial.begin(115200);
  mmWave.begin(&mmWaveSerial);
}

void loop() {
  if (mmWave.update(100)) {
    // Heart rate (bpm) and its running mean since boot
    static float mean_heart_rate = 0.0f;  // static: kept between loop() calls
    static int sample_count = 0;
    float heart_rate;
    if (mmWave.getHeartRate(heart_rate)) {
      sample_count++;
      mean_heart_rate += (heart_rate - mean_heart_rate) / sample_count;
      Serial.printf("heart_rate:%.2f\n", heart_rate);
      Serial.printf("heart_rate_mean:%.2f\n", mean_heart_rate);
    }

    // Breath rate (breaths per minute)
    float breath_rate;
    if (mmWave.getBreathRate(breath_rate)) {
      Serial.printf("breath_rate:%.2f\n", breath_rate);
    }

    // Distance to the person
    float distance;
    if (mmWave.getDistance(distance)) {
      Serial.printf("distance:%.2f\n", distance);
    }

    // Someone in front of the sensor (1) or not (0)
    Serial.printf("presence:%d\n", mmWave.isHumanDetected() ? 1 : 0);

    // Breathing / heartbeat waveforms (signal shape, not rates)
    float total_phase, breath_phase, heart_phase;
    if (mmWave.getHeartBreathPhases(total_phase, breath_phase, heart_phase)) {
      Serial.printf("total_phase:%.2f\n", total_phase);
      Serial.printf("breath_phase:%.2f\n", breath_phase);
      Serial.printf("heart_phase:%.2f\n", heart_phase);
    }
  }
}
