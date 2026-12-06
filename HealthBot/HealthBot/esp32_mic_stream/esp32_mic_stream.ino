#include <WiFi.h>
#include <WiFiUdp.h>
#include "driver/i2s_std.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/stream_buffer.h"
#include <SparkFun_Bio_Sensor_Hub_Library.h>
#include <Wire.h>

// ============================ USER SETTINGS ================================

#define USE_AP_MODE 0

const char *WIFI_SSID = "OLIN-DEVICES";
const char *WIFI_PASS = "Design&Build&Test@Olin#2026";

const char *AP_SSID = "ESP32-Mic";
const char *AP_PASS = "micstream123";

const char *FIXED_PC_IP = "192.168.32.121";

#define WIFI_TX_POWER WIFI_POWER_11dBm

// --- Shared I2S Pins (ESP32-S3 N16R8) ---
#define I2S_BCLK_PIN 4
#define I2S_WS_PIN   5
#define I2S_DIN_PIN  6   // Microphone SD -> ESP32 RX
#define I2S_DOUT_PIN 7   // ESP32 TX -> MAX98357A DIN

// --- Audio ---
#define SAMPLE_RATE 16000
#define SAMPLES_PER_PACKET 64
#define MIC_GAIN 16.0f
#define MIC_SLOT I2S_STD_SLOT_LEFT

// --- Speaker settings ---
#define SPK_GAIN 1.0f
#define SPK_PREBUFFER_MS 80
#define SPK_BUFFER_BYTES (16 * 1024)

#define MUTE_MIC_WHILE_SPEAKING 1
#define MIC_MUTE_HOLD_MS 400
#define SPK_BOOT_BEEP 1

// --- UDP ports ---
#define ESP_PORT 5006
#define PC_PORT 5005
#define SPK_UDP_PORT 5007
#define CLIENT_TIMEOUT_MS 5000

// --- Debug CSV capture ---
#define CSV_CAPTURE_MS 1000

// --- PPG sensor pins---
int resPin = 40;
int mfioPin = 20;

#define PPG_PC_PORT 5008
#define PPG_INTERVAL_MS 250

struct __attribute__((packed)) PpgPacket {
  char magic[4];        // "PPG0"
  uint32_t seq;
  uint32_t ms;
  uint16_t heartRate;
  uint8_t confidence;
  uint16_t oxygen;
  uint8_t status;
};

static uint32_t lastPpgMs = 0;
static uint32_t ppgSeq = 0;

static void sendPpgIfNeeded() {
  if (millis() - lastPpgMs < PPG_INTERVAL_MS) return;
  lastPpgMs = millis();

  body = bioHub.readBpm();

  PpgPacket p;
  memcpy(p.magic, "PPG0", 4);
  p.seq = ppgSeq++;
  p.ms = lastPpgMs;
  p.heartRate = body.heartRate;
  p.confidence = body.confidence;
  p.oxygen = body.oxygen;
  p.status = body.status;

  // send to the laptop if known, otherwise broadcast so the receiver still gets it
  udp.beginPacket(haveTarget ? targetIP : broadcastAddress(), PPG_PC_PORT);
  udp.write((const uint8_t *)&p, sizeof(p));
  udp.endPacket();
}

// Takes address, reset pin, and MFIO pin.
SparkFun_Bio_Sensor_Hub bioHub(resPin, mfioPin); 

bioData body;  

// ===========================================================================

struct __attribute__((packed)) AudioPacket {
  char magic[4];
  uint32_t seq;
  uint16_t sampleRate;
  uint16_t numSamples;
  int16_t samples[SAMPLES_PER_PACKET];
};

// Full-duplex I2S handles sharing BCLK (GPIO4) and WS (GPIO5)
static i2s_chan_handle_t txHandle = nullptr;   // speaker
static i2s_chan_handle_t rxHandle = nullptr;   // mic

// 32-bit stereo frames used on the shared bus (2 x int32_t per audio frame)
static int32_t rawRxStereo[SAMPLES_PER_PACKET * 2];
static AudioPacket pkt;
static WiFiUDP udp;
static WiFiUDP spkUdp;

static StreamBufferHandle_t spkBuf = nullptr;
static uint8_t spkPkt[1500];
static volatile uint32_t lastSpeakingMs = 0;
static volatile uint32_t spkUnderruns = 0;

static IPAddress targetIP;
static uint16_t targetPort = PC_PORT;
static bool haveTarget = false;
static bool fixedTarget = false;
static uint32_t lastHelloMs = 0;
static uint32_t lastBeaconMs = 0;

static float dcPrevIn = 0.0f, dcPrevOut = 0.0f;

static uint32_t statLastMs = 0;
static uint32_t statPackets = 0, statSendFails = 0;
static int32_t statPeak = 0;

#define CSV_CAPTURE_SAMPLES (SAMPLE_RATE * CSV_CAPTURE_MS / 1000)
static int32_t *csvRaw = nullptr;
static int16_t *csvOut = nullptr;
static size_t csvCount = 0;
static bool csvCapturing = false;
static bool csvStreaming = false;

// ---------------------------------------------------------------------------

static void speakerTask(void *);

static void playBootBeep() {
  int32_t st[512]; // 256 stereo 32-bit frames
  const int half = SAMPLE_RATE / 440 / 2;
  int32_t sample = (int32_t)15000 << 16; // scale 16-bit amplitude into 32-bit slot
  int count = 0;
  size_t written = 0;

  for (int done = 0; done < SAMPLE_RATE; done += 256) {
    for (int i = 0; i < 256; i++) {
      if (count % half == 0) sample = -sample;
      count++;
      st[2 * i] = st[2 * i + 1] = sample;
    }
    i2s_channel_write(txHandle, st, sizeof(st), &written, portMAX_DELAY);
  }
}

// Single full-duplex I2S_NUM_0 channel: 32-bit stereo slots on shared BCLK/WS
static void setupFullDuplexI2S() {
  spkBuf = xStreamBufferCreate(SPK_BUFFER_BYTES, 1);

  i2s_chan_config_t chanCfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
  chanCfg.dma_desc_num = max(4, SAMPLE_RATE * 128 / 1000 / SAMPLES_PER_PACKET);
  chanCfg.dma_frame_num = SAMPLES_PER_PACKET;
  chanCfg.auto_clear = true; // output zeros automatically if TX DMA underruns

  // Passing both &txHandle and &rxHandle creates a single full-duplex channel
  ESP_ERROR_CHECK(i2s_new_channel(&chanCfg, &txHandle, &rxHandle));

  // Shared clock & slot format: 32-bit stereo Philips I2S (64 BCLK per frame)
  // - INMP441 puts 24-bit data in the top 24 bits of its active slot
  // - MAX98357A accepts 16-bit or 32-bit stereo slots seamlessly
  i2s_std_config_t stdCfg = {
    .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(SAMPLE_RATE),
    .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO),
    .gpio_cfg = {
      .mclk = I2S_GPIO_UNUSED,
      .bclk = (gpio_num_t)I2S_BCLK_PIN,
      .ws = (gpio_num_t)I2S_WS_PIN,
      .dout = (gpio_num_t)I2S_DOUT_PIN,
      .din = (gpio_num_t)I2S_DIN_PIN,
      .invert_flags = {
        .mclk_inv = false,
        .bclk_inv = false,
        .ws_inv = false,
      },
    },
  };

  ESP_ERROR_CHECK(i2s_channel_init_std_mode(txHandle, &stdCfg));
  ESP_ERROR_CHECK(i2s_channel_init_std_mode(rxHandle, &stdCfg));

  ESP_ERROR_CHECK(i2s_channel_enable(txHandle));
  ESP_ERROR_CHECK(i2s_channel_enable(rxHandle));

#if SPK_BOOT_BEEP
  Serial.println("Speaker test: playing a 1 s tone (no WiFi involved)");
  playBootBeep();
#endif

  xTaskCreatePinnedToCore(speakerTask, "speaker", 4096, nullptr, 5, nullptr, 1);
}

static void speakerTask(void *) {
  const size_t prebuffer = (size_t)SAMPLE_RATE * 2 * SPK_PREBUFFER_MS / 1000;
  int16_t mono[256];
  int32_t stereo32[512]; // 256 stereo frames * 2 channels (L + R)
  bool playing = false;
  size_t written = 0;

  for (;;) {
    if (!playing && xStreamBufferBytesAvailable(spkBuf) >= prebuffer) playing = true;

    int samples = 0;
    if (playing) {
      size_t n = xStreamBufferReceive(spkBuf, mono, sizeof(mono), 0);
      samples = n / 2;
      if (samples == 0) {
        playing = false;
        spkUnderruns++;
      }
    }

    if (samples == 0) {
      memset(stereo32, 0, sizeof(stereo32));
      samples = 256;
    } else {
      lastSpeakingMs = millis();
      for (int i = 0; i < samples; i++) {
        float v = mono[i] * SPK_GAIN;
        if (v > 32767.0f) v = 32767.0f;
        if (v < -32768.0f) v = -32768.0f;
        // Shift 16-bit PCM sample into upper 16 bits of the 32-bit I2S slot
        int32_t s32 = ((int32_t)(int16_t)v) << 16;
        stereo32[2 * i] = stereo32[2 * i + 1] = s32;
      }
    }
    i2s_channel_write(txHandle, stereo32, samples * 2 * sizeof(int32_t), &written, portMAX_DELAY);
  }
}

static void setupWiFi() {
#if USE_AP_MODE
  WiFi.mode(WIFI_AP);
  WiFi.softAP(AP_SSID, AP_PASS);
  WiFi.setTxPower(WIFI_TX_POWER);
  WiFi.setSleep(false);
  Serial.printf("Access point \"%s\" started. Connect the laptop to it.\n", AP_SSID);
  Serial.printf("ESP32 IP: %s\n", WiFi.softAPIP().toString().c_str());
#else
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  WiFi.setTxPower(WIFI_TX_POWER);
  Serial.printf("Connecting to \"%s\"", WIFI_SSID);
  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED) {
    delay(250);
    Serial.print('.');
    if (millis() - start > 20000) {
      Serial.println("\nStill not connected - check WIFI_SSID / WIFI_PASS. "
                     "The ESP32 only supports 2.4 GHz networks.");
      start = millis();
    }
  }
  Serial.printf("\nConnected. ESP32 IP: %s  RSSI: %d dBm\n",
                WiFi.localIP().toString().c_str(), WiFi.RSSI());
#endif
}

static IPAddress broadcastAddress() {
#if USE_AP_MODE
  return WiFi.softAPBroadcastIP();
#else
  return WiFi.broadcastIP();
#endif
}

static void checkIncoming() {
  while (udp.parsePacket() > 0) {
    char buf[16] = {0};
    int len = udp.read((uint8_t *)buf, sizeof(buf) - 1);
    if (len >= 5 && memcmp(buf, "HELLO", 5) == 0 && !fixedTarget) {
      IPAddress from = udp.remoteIP();
      uint16_t port = udp.remotePort();
      if (!haveTarget || from != targetIP || port != targetPort) {
        Serial.printf("Laptop found at %s:%u - streaming\n", from.toString().c_str(), port);
      }
      targetIP = from;
      targetPort = port;
      haveTarget = true;
      lastHelloMs = millis();
    }
  }

  if (haveTarget && !fixedTarget && millis() - lastHelloMs > CLIENT_TIMEOUT_MS) {
    Serial.println("Laptop stopped responding - back to searching");
    haveTarget = false;
  }
}

static void checkSpeakerUdp() {
  while (spkUdp.parsePacket() > 0) {
    int n = spkUdp.read(spkPkt, sizeof(spkPkt));
    n &= ~1;
    if (n > 0) xStreamBufferSend(spkBuf, spkPkt, n, 0);
  }
}

static void sendBeaconIfNeeded() {
  if (haveTarget) return;
  if (millis() - lastBeaconMs < 1000) return;
  lastBeaconMs = millis();
  udp.beginPacket(broadcastAddress(), PC_PORT);
  udp.write((const uint8_t *)"ESP32MIC", 8);
  udp.endPacket();
  Serial.println("Waiting for laptop (run esp32_mic_receiver.py)...");
}

static void captureBlock() {
  size_t bytesRead = 0;
  // Read stereo frames (L = index 2*i, R = index 2*i + 1)
  i2s_channel_read(rxHandle, rawRxStereo, sizeof(rawRxStereo), &bytesRead, portMAX_DELAY);
  size_t n = bytesRead / (2 * sizeof(int32_t));
  int slotOffset = (MIC_SLOT == I2S_STD_SLOT_RIGHT) ? 1 : 0;

  for (size_t i = 0; i < n; i++) {
    int32_t rawWord = rawRxStereo[2 * i + slotOffset];
    float x = (float)(rawWord >> 8);

    float y = x - dcPrevIn + 0.995f * dcPrevOut;
    dcPrevIn = x;
    dcPrevOut = y;

    float s = y * (MIC_GAIN / 256.0f);
    if (s > 32767.0f) s = 32767.0f;
    if (s < -32768.0f) s = -32768.0f;
    int16_t v = (int16_t)s;
    pkt.samples[i] = v;

    int32_t a = v < 0 ? -(int32_t)v : v;
    if (a > statPeak) statPeak = a;

    if (csvCapturing && csvCount < CSV_CAPTURE_SAMPLES) {
      csvRaw[csvCount] = rawWord;
      csvOut[csvCount] = v;
      csvCount++;
    }
  }
  pkt.numSamples = (uint16_t)n;

#if MUTE_MIC_WHILE_SPEAKING
  if (lastSpeakingMs != 0 && millis() - lastSpeakingMs < MIC_MUTE_HOLD_MS) {
    memset(pkt.samples, 0, n * sizeof(int16_t));
  }
#endif
}

static void printStats() {
  uint32_t now = millis();
  if (now - statLastMs < 2000) return;
  float db = statPeak > 0 ? 20.0f * log10f(statPeak / 32768.0f) : -INFINITY;
  Serial.printf("[%s] peak %6.1f dBFS | sent %lu pkts (%lu failed) | RSSI %d dBm | spk buf %u ms, underruns %lu | heap %lu (min %lu)\n",
                haveTarget ? "streaming" : "waiting  ", db,
                (unsigned long)statPackets, (unsigned long)statSendFails,
                WiFi.getMode() == WIFI_AP ? 0 : WiFi.RSSI(),
                (unsigned)(xStreamBufferBytesAvailable(spkBuf) * 1000 / (SAMPLE_RATE * 2)),
                (unsigned long)spkUnderruns,
                (unsigned long)ESP.getFreeHeap(), (unsigned long)ESP.getMinFreeHeap());
  statPeak = 0;
  statPackets = 0;
  statSendFails = 0;
  statLastMs = now;
}

static void startCsvCapture() {
  csvRaw = (int32_t *)malloc(CSV_CAPTURE_SAMPLES * sizeof(int32_t));
  csvOut = (int16_t *)malloc(CSV_CAPTURE_SAMPLES * sizeof(int16_t));
  if (!csvRaw || !csvOut) {
    Serial.printf("CSV_ERROR not enough memory for %d samples (largest free block %lu bytes). "
                  "Lower CSV_CAPTURE_MS.\n",
                  CSV_CAPTURE_SAMPLES, (unsigned long)ESP.getMaxAllocHeap());
    free(csvRaw);
    free(csvOut);
    csvRaw = nullptr;
    csvOut = nullptr;
    return;
  }
  csvCount = 0;
  csvStreaming = haveTarget;
  csvCapturing = true;
  Serial.printf("Capturing %d ms of audio for CSV...\n", CSV_CAPTURE_MS);
}

static void checkSerial() {
  while (Serial.available() > 0) {
    char c = Serial.read();
    if ((c == 'c' || c == 'C') && !csvCapturing) startCsvCapture();
  }
}

static void dumpCsvIfDone() {
  if (!csvCapturing || csvCount < CSV_CAPTURE_SAMPLES) return;
  csvCapturing = false;

  Serial.printf("CSV_BEGIN samples=%u rate=%d gain=%.1f streaming=%d rssi=%d\n",
                (unsigned)csvCount, SAMPLE_RATE, MIC_GAIN, (csvStreaming && haveTarget) ? 1 : 0,
                WiFi.getMode() == WIFI_AP ? 0 : WiFi.RSSI());
  Serial.println("sample,raw32_hex,mic24,out16");
  for (size_t i = 0; i < csvCount; i++) {
    Serial.printf("%u,%08lX,%ld,%d\n", (unsigned)i, (unsigned long)(uint32_t)csvRaw[i],
                  (long)(csvRaw[i] >> 8), csvOut[i]);
  }
  Serial.println("CSV_END");

  free(csvRaw);
  free(csvOut);
  csvRaw = nullptr;
  csvOut = nullptr;
}

// ---------------------------------------------------------------------------

void setup() {
  Serial.begin(115200);

  //setting up ppg sensor
  Wire.begin();
  int result = bioHub.begin();
  if (result == 0) // Zero errors!
    Serial.println("Sensor started!");
  else
    Serial.println("Could not communicate with the sensor!");
 
  Serial.println("Configuring Sensor...."); 
  int error = bioHub.configBpm(MODE_ONE); // Configuring just the BPM settings. 
  if(error == 0){ // Zero errors!
    Serial.println("Sensor configured.");
  }
  else {
    Serial.println("Error configuring sensor.");
    Serial.print("Error: "); 
    Serial.println(error); 
  }

  // Data lags a bit behind the sensor, if you're finger is on the sensor when
  // it's being configured this delay will give some time for the data to catch
  // up. 
  Serial.println("Loading up the buffer with data....");
  delay(4000); 

  Serial.println("\nESP32-S3 INMP441 UDP mic streamer + I2S speaker");

  setupWiFi();
  udp.begin(ESP_PORT);
  spkUdp.begin(SPK_UDP_PORT);
  Serial.printf("Speaker: send 16-bit mono %d Hz PCM to %s:%u\n", SAMPLE_RATE,
#if USE_AP_MODE
                WiFi.softAPIP().toString().c_str(),
#else
                WiFi.localIP().toString().c_str(),
#endif
                SPK_UDP_PORT);

  if (strlen(FIXED_PC_IP) > 0 && targetIP.fromString(FIXED_PC_IP)) {
    fixedTarget = true;
    haveTarget = true;
    targetPort = PC_PORT;
    Serial.printf("Streaming to fixed address %s:%u\n", FIXED_PC_IP, PC_PORT);
  }

  setupFullDuplexI2S();

  // Discard ~300 ms while INMP441 stabilizes
  for (int i = 0; i < (SAMPLE_RATE * 3 / 10) / SAMPLES_PER_PACKET; i++) captureBlock();

  memcpy(pkt.magic, "AUD0", 4);
  pkt.seq = 0;
  pkt.sampleRate = SAMPLE_RATE;
  statLastMs = millis();
}

void loop() {
  captureBlock();

  checkIncoming();
  checkSpeakerUdp();
  checkSerial();
  sendBeaconIfNeeded();

  if (haveTarget) {
    size_t len = offsetof(AudioPacket, samples) + pkt.numSamples * sizeof(int16_t);
    udp.beginPacket(targetIP, targetPort);
    udp.write((const uint8_t *)&pkt, len);
    if (udp.endPacket()) statPackets++;
    else statSendFails++;
    pkt.seq++;
  }
  body = bioHub.readBpm();
  // Serial.print("Heartrate: ");
  // Serial.println(body.heartRate); 
  // Serial.print("Confidence: ");
  // Serial.println(body.confidence); 
  sendPpgIfNeeded();
  dumpCsvIfDone();
  printStats();
}
