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

void setup() {
Serial.begin(115200);
mmWave.begin(&mmWaveSerial);
}

void loop()
{
  if (mmWave.update(100))
  {

  //float heart_rate;
  //if (mmWave.getHeartRate(heart_rate)) {
  //  Serial.printf("heart_rate: %.2f\n", heart_rate);
  //}

  //float distance;
  //if (mmWave.getDistance(distance)) {
  //  Serial.printf("distance: %.2f\n", distance);
  //}

  float total_phase, breath_phase, heart_phase;
  if (mmWave.getHeartBreathPhases(total_phase, breath_phase, heart_phase)) {
    Serial.printf("breath:%.2f,heart:%.2f\n", breath_phase, heart_phase);
  }
  }

  float heart_rate = 0.0f;
  float mean_heart_rate = 0.0f;
  int sample_count = 0;
  if (mmWave.getHeartRate(heart_rate)) {
      sample_count++;
      // Running average formula: new_mean = old_mean + (new_val - old_mean) / count
      mean_heart_rate += (heart_rate - mean_heart_rate) / sample_count;

      Serial.printf("Current: %.2f | Mean: %.2f\n", heart_rate, mean_heart_rate);
  }
}