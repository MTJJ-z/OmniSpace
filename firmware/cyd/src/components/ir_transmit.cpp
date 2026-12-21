#include "ir_transmit.h"

#include <Arduino.h>
#include <IRsend.h>
#include <IRutils.h>
#include "board/pins.h"
#include <cstring>

namespace infrared {
namespace {
IRsend irsend(Pins::irSend);
bool irRc5Toggle = false, irRc6Toggle = false;
}  // namespace

void beginTransmitter() { irsend.begin(); }

void sendSlot(const IrSlot &slot) {
  uint16_t timings[IR_MAX_RAW];
  for (uint16_t i = 0; i < slot.count; i++)
    timings[i] = slot.raw[i];
  irsend.sendRaw(timings, slot.count, IR_ASSUMED_KHZ);
}

void sendRaw(const RawSignal &signal) {
  irsend.enableIROut(signal.frequency, signal.duty);
  for (uint16_t n = 0; n < signal.count; n++) {
    if (n & 1)
      irsend.space(signal.timings[n]);
    else
      irsend.mark(static_cast<uint16_t>(signal.timings[n]));
  }
  if (signal.count & 1)
    irsend.space(0);
}

bool sendParsed(const ParsedSignal &signal) {
  const auto address = signal.address;
  const auto code = signal.command;
  const auto bits = signal.bits;
  bool sent = false;
  if (!strcmp(signal.protocol, "NEC") && bits == 32 && address <= 0xFF && code <= 0xFF)
    sent = irsend.send(NEC, irsend.encodeNEC(address, code), bits);
  else if (!strcmp(signal.protocol, "NECEXT") && bits == 32 && address <= 0xFFFF &&
           code <= 0xFFFF) {
    const uint32_t wire = (reverseBits(address & 0xFF, 8) << 24) |
                          (reverseBits((address >> 8) & 0xFF, 8) << 16) |
                          (reverseBits(code & 0xFF, 8) << 8) | reverseBits((code >> 8) & 0xFF, 8);
    sent = irsend.send(NEC, wire, bits);
  } else if (!strcmp(signal.protocol, "NEC42") && bits == 42 && address <= 0x1FFF && code <= 0xFF) {
    const uint64_t wire =
        (reverseBits(address, 13) << 29) | (reverseBits((~address) & 0x1FFF, 13) << 16) |
        (static_cast<uint64_t>(reverseBits(code, 8)) << 8) | reverseBits((~code) & 0xFF, 8);
    sent = irsend.send(NEC, wire, bits);
  } else if (!strcmp(signal.protocol, "NEC42EXT") && bits == 42 && address <= 0x3FFFFFF &&
             code <= 0xFFFF) {
    const uint64_t wire = (reverseBits(address, 26) << 16) | reverseBits(code, 16);
    sent = irsend.send(NEC, wire, bits);
  } else if (!strcmp(signal.protocol, "SAMSUNG") && bits == 32 && address <= 0xFF && code <= 0xFF)
    sent = irsend.send(SAMSUNG, irsend.encodeSAMSUNG(address, code), bits);
  else if (!strcmp(signal.protocol, "SONY") && (bits == 12 || bits == 15 || bits == 20) &&
           address <= 0x1FFF && code <= 0x7F)
    sent = irsend.send(SONY, irsend.encodeSony(bits, code, address, address >> 5), bits, 2);
  else if (!strcmp(signal.protocol, "RC5") && bits == 14 && address <= 0x1F && code <= 0x3F) {
    sent = irsend.send(RC5, irsend.encodeRC5(address, code, irRc5Toggle), 12);
    irRc5Toggle = !irRc5Toggle;
  } else if (!strcmp(signal.protocol, "RC5X") && bits == 14 && address <= 0x1F && code <= 0x7F) {
    sent = irsend.send(RC5X, irsend.encodeRC5X(address, code, irRc5Toggle), 13);
    irRc5Toggle = !irRc5Toggle;
  } else if (!strcmp(signal.protocol, "RC6") && bits == 21 && address <= 0xFF && code <= 0xFF) {
    sent = irsend.send(RC6,
                       irRc6Toggle ? irsend.toggleRC6(irsend.encodeRC6(address, code), 20)
                                   : irsend.encodeRC6(address, code),
                       20);
    irRc6Toggle = !irRc6Toggle;
  } else if (!strcmp(signal.protocol, "PIONEER") && bits == 33 && address <= 0xFF && code <= 0xFF) {
    const uint32_t frame = (reverseBits(address, 8) << 24) |
                           (reverseBits((~address) & 0xFF, 8) << 16) | (reverseBits(code, 8) << 8) |
                           reverseBits((~code) & 0xFF, 8);
    sent = irsend.send(PIONEER, frame, 32);
  }
  return sent;
}
}  // namespace infrared
