// ESP32-S3 (N16R8) I/O board for HealthBot, connected to the Pi by one USB cable.
//
//   INMP441 mic  --I2S-->  ESP32  --USB serial-->  Pi   (mic audio, PPG readings, log text)
//   MAX98357A    <--I2S--  ESP32  <--USB serial--  Pi   (speaker audio)
//   MAX32664 PPG --I2C-->  ESP32
//
// Plug the Pi into the board's native "USB" port (shows as 303a:1001 in lsusb).
// Arduino IDE: Tools -> USB CDC On Boot -> Enabled
//              Tools -> USB Mode -> Hardware CDC and JTAG
//
// Every message in both directions is one frame:
//   0xA5 0x5A | payload length (uint16, little-endian) | payload | XOR of payload bytes
// Payloads start with a 4-byte tag:
//   "AUD0"  ESP32 -> Pi   mic audio   (AudioPacket below)
//   "PPG0"  ESP32 -> Pi   PPG reading (PpgPacket below)
//   "LOG0"  ESP32 -> Pi   a line of log text
//   "SPK0"  Pi -> ESP32   speaker audio, 16-bit mono PCM at SAMPLE_RATE
// Nothing else may be printed to Serial: plain text would corrupt the stream.

#include "driver/i2s_std.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/stream_buffer.h"
#include <SparkFun_Bio_Sensor_Hub_Library.h>
#include <Wire.h>
#include <stdarg.h>

// ============================ USER SETTINGS ================================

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

// --- USB serial link ---
#define SERIAL_BUFFER_BYTES 4096   // USB TX and RX buffers
#define MAX_PAYLOAD 1024
#define STATS_INTERVAL_MS 5000

// --- PPG sensor (SparkFun MAX30101 + MAX32664) ---
// SDA/SCL use the board's default I2C pins (GPIO 8 / 9 on most ESP32-S3 boards).
// MFIO must not be GPIO 19/20: those are the native USB data lines.
int resPin = 40;
int mfioPin = 15;
#define PPG_INTERVAL_MS 250

// ===========================================================================

struct __attribute__((packed)) AudioPacket {
  char magic[4];        // "AUD0"
  uint32_t seq;
  uint16_t sampleRate;
  uint16_t numSamples;
  int16_t samples[SAMPLES_PER_PACKET];
};

struct __attribute__((packed)) PpgPacket {
  char magic[4];        // "PPG0"
  uint32_t seq;
  uint32_t ms;
  uint16_t heartRate;
  uint8_t confidence;
  uint16_t oxygen;
  uint8_t status;
};

// Takes reset pin and MFIO pin.
SparkFun_Bio_Sensor_Hub bioHub(resPin, mfioPin);
bioData body;

static uint32_t lastPpgMs = 0;
static uint32_t ppgSeq = 0;

// Full-duplex I2S handles sharing BCLK (GPIO4) and WS (GPIO5)
static i2s_chan_handle_t txHandle = nullptr;   // speaker
static i2s_chan_handle_t rxHandle = nullptr;   // mic

// 32-bit stereo frames used on the shared bus (2 x int32_t per audio frame)
static int32_t rawRxStereo[SAMPLES_PER_PACKET * 2];
static AudioPacket pkt;

static StreamBufferHandle_t spkBuf = nullptr;
static volatile uint32_t lastSpeakingMs = 0;
static volatile uint32_t spkUnderruns = 0;

static float dcPrevIn = 0.0f, dcPrevOut = 0.0f;

static uint32_t statLastMs = 0;
static uint32_t statPackets = 0, statDropped = 0, statBadFrames = 0;
static int32_t statPeak = 0;

// ---------------------------------------------------------------------------
// Framing

// Send one frame, or drop it whole if the USB buffer can't take it right now
// (Pi not reading). Never blocks, so the mic loop keeps up.
static bool sendFrame(const void *payload, uint16_t len) {
  if (Serial.availableForWrite() < len + 5) return false;
  const uint8_t *p = (const uint8_t *)payload;
  uint8_t sum = 0;
  for (uint16_t i = 0; i < len; i++) sum ^= p[i];
  uint8_t head[4] = {0xA5, 0x5A, (uint8_t)(len & 0xFF), (uint8_t)(len >> 8)};
  Serial.write(head, 4);
  Serial.write(p, len);
  Serial.write(sum);
  return true;
}

// printf-style log line, sent to the Pi as a "LOG0" frame
static void hostLog(const char *fmt, ...) {
  char buf[200];
  memcpy(buf, "LOG0", 4);
  va_list args;
  va_start(args, fmt);
  int n = vsnprintf(buf + 4, sizeof(buf) - 4, fmt, args);
  va_end(args);
  if (n < 0) return;
  if (n > (int)sizeof(buf) - 5) n = sizeof(buf) - 5;
  sendFrame(buf, 4 + n);
}

// Incoming frame parser state
static uint8_t rxPayload[MAX_PAYLOAD];
static uint16_t rxLen = 0, rxPos = 0;
static uint8_t rxSum = 0;
static int rxState = 0;  // 0: want 0xA5, 1: want 0x5A, 2: len lo, 3: len hi, 4: payload, 5: checksum

static void handleFrame(const uint8_t *p, uint16_t len) {
  if (len >= 4 && memcmp(p, "SPK0", 4) == 0) {
    uint16_t n = (len - 4) & ~1;  // whole 16-bit samples only
    if (n > 0) xStreamBufferSend(spkBuf, p + 4, n, 0);
  }
}

static void checkSerialIn() {
  while (Serial.available() > 0) {
    uint8_t b = Serial.read();
    switch (rxState) {
      case 0: if (b == 0xA5) rxState = 1; break;
      case 1: rxState = (b == 0x5A) ? 2 : (b == 0xA5 ? 1 : 0); break;
      case 2: rxLen = b; rxState = 3; break;
      case 3:
        rxLen |= (uint16_t)b << 8;
        if (rxLen == 0 || rxLen > MAX_PAYLOAD) { statBadFrames++; rxState = 0; break; }
        rxPos = 0; rxSum = 0; rxState = 4;
        break;
      case 4:
        rxPayload[rxPos++] = b;
        rxSum ^= b;
        if (rxPos == rxLen) rxState = 5;
        break;
      case 5:
        if (b == rxSum) handleFrame(rxPayload, rxLen);
        else statBadFrames++;
        rxState = 0;
        break;
    }
  }
}

// ---------------------------------------------------------------------------
// PPG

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
  sendFrame(&p, sizeof(p));
}

// ---------------------------------------------------------------------------
// Audio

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
  playBootBeep();  // 1 s tone: proves the amp and speaker work before the Pi is involved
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
  if (now - statLastMs < STATS_INTERVAL_MS) return;
  float db = statPeak > 0 ? 20.0f * log10f(statPeak / 32768.0f) : -INFINITY;
  hostLog("mic peak %.1f dBFS | sent %lu pkts, dropped %lu | bad rx frames %lu | spk buf %u ms, underruns %lu | heap %lu",
          db, (unsigned long)statPackets, (unsigned long)statDropped, (unsigned long)statBadFrames,
          (unsigned)(xStreamBufferBytesAvailable(spkBuf) * 1000 / (SAMPLE_RATE * 2)),
          (unsigned long)spkUnderruns, (unsigned long)ESP.getFreeHeap());
  statPeak = 0;
  statPackets = 0;
  statDropped = 0;
  statLastMs = now;
}

// ---------------------------------------------------------------------------

void setup() {
  Serial.setRxBufferSize(SERIAL_BUFFER_BYTES);
  Serial.setTxBufferSize(SERIAL_BUFFER_BYTES);
  Serial.begin(115200);         // baud is ignored on native USB
  Serial.setTxTimeoutMs(0);     // never wait for the Pi: drop instead

  // setting up ppg sensor
  Wire.begin();
  int result = bioHub.begin();
  if (result == 0) // Zero errors!
    hostLog("PPG sensor started");
  else
    hostLog("PPG: could not communicate with the sensor (error %d)", result);

  int error = bioHub.configBpm(MODE_ONE); // Configuring just the BPM settings.
  if (error == 0)
    hostLog("PPG sensor configured");
  else
    hostLog("PPG: error configuring sensor (error %d)", error);

  // Data lags a bit behind the sensor, if your finger is on the sensor when
  // it's being configured this delay will give some time for the data to catch
  // up.
  delay(4000);

  setupFullDuplexI2S();

  // Discard ~300 ms while INMP441 stabilizes
  for (int i = 0; i < (SAMPLE_RATE * 3 / 10) / SAMPLES_PER_PACKET; i++) captureBlock();

  memcpy(pkt.magic, "AUD0", 4);
  pkt.seq = 0;
  pkt.sampleRate = SAMPLE_RATE;
  statLastMs = millis();
  hostLog("ESP32-S3 ready: mic, speaker and PPG over USB serial");
}

void loop() {
  captureBlock();
  checkSerialIn();

  size_t len = offsetof(AudioPacket, samples) + pkt.numSamples * sizeof(int16_t);
  if (sendFrame(&pkt, len)) statPackets++;
  else statDropped++;
  pkt.seq++;

  sendPpgIfNeeded();
  printStats();
}
