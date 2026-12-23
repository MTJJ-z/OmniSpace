#include "ir_model.h"

namespace infrared {
std::string irSlotName(uint8_t slot) { return "红外槽位 " + std::to_string(slot + 1); }

namespace {
void addCapture(JsonArray components) {
  JsonObject capture = components.createNestedObject();
  capture["id"] = "ir.capture";
  capture["platform"] = "switch";
  capture["name"] = "红外学习模式";
  capture["state_key"] = "ir_capture";
  JsonArray captureCommands = capture.createNestedArray("commands");
  JsonObject captureSet = captureCommands.createNestedObject();
  captureSet["id"] = "set";
  captureSet["action"] = "ir.capture.set";
  captureSet["name"] = "设置学习模式";
  JsonArray captureParams = captureSet.createNestedArray("parameters");
  JsonObject enabled = captureParams.createNestedObject();
  enabled["name"] = "enabled";
  enabled["type"] = "boolean";
  JsonObject captureControl = capture.createNestedObject("control");
  captureControl["command_id"] = "set";
  captureControl["value_parameter"] = "enabled";
}

void addSelector(JsonArray components) {
  JsonObject selector = components.createNestedObject();
  selector["id"] = "ir.library";
  selector["platform"] = "select";
  selector["name"] = "红外码槽位";
  selector["state_key"] = "ir_selected_slot";
  JsonArray options = selector.createNestedArray("options");
  for (uint8_t i = 0; i < IR_SLOT_COUNT; i++)
    options.add(std::to_string(i + 1));
  JsonArray selectCommands = selector.createNestedArray("commands");
  JsonObject selectSet = selectCommands.createNestedObject();
  selectSet["id"] = "set";
  selectSet["action"] = "ir.slot.select";
  selectSet["name"] = "选择码槽位";
  JsonArray selectParams = selectSet.createNestedArray("parameters");
  JsonObject slotParam = selectParams.createNestedObject();
  slotParam["name"] = "slot";
  slotParam["type"] = "string";
  JsonObject selectControl = selector.createNestedObject("control");
  selectControl["command_id"] = "set";
  selectControl["value_parameter"] = "slot";
}

JsonObject integerParam(JsonArray params, const char *name, uint32_t minValue, uint32_t maxValue) {
  JsonObject param = params.createNestedObject();
  param["name"] = name;
  param["type"] = "integer";
  param["min"] = minValue;
  param["max"] = maxValue;
  return param;
}

void addSignal(JsonArray components) {
  JsonObject signal = components.createNestedObject();
  signal["id"] = "ir.signal";
  signal["platform"] = "sensor";
  signal["name"] = "最近红外信号";
  signal["state_key"] = "ir_signal";
  signal["icon"] = "mdi:remote";
  JsonArray signalCommands = signal.createNestedArray("commands");
  JsonObject send = signalCommands.createNestedObject();
  send["id"] = "send_raw";
  send["action"] = "ir.send_raw";
  send["name"] = "发送原始波形";
  JsonArray params = send.createNestedArray("parameters");
  JsonObject rawParam = params.createNestedObject();
  rawParam["name"] = "raw";
  rawParam["type"] = "integer_array";
  rawParam["min_items"] = IR_MIN_RAW;
  rawParam["max_items"] = IR_MAX_RAW;
  integerParam(params, "frequency_khz", IR_MIN_KHZ, IR_MAX_KHZ);
  integerParam(params, "duty_cycle", IR_MIN_DUTY, IR_MAX_DUTY);
  JsonObject parsedSend = signalCommands.createNestedObject();
  parsedSend["id"] = "send_parsed";
  parsedSend["action"] = "ir.send_parsed";
  parsedSend["name"] = "发送解析协议码";
  JsonArray parsedParams = parsedSend.createNestedArray("parameters");
  JsonObject protocolParam = parsedParams.createNestedObject();
  protocolParam["name"] = "protocol";
  protocolParam["type"] = "string";
  integerParam(parsedParams, "address", 0, 65535);
  integerParam(parsedParams, "command", 0, 65535);
  integerParam(parsedParams, "bits", 1, 64);
  integerParam(parsedParams, "vendor_data", 0, 4294967295u)["required"] = false;
}

void addSlot(JsonArray components, uint8_t index, const IrSlot &slot) {
  const auto number = std::to_string(index + 1);
  JsonObject saved = components.createNestedObject();
  saved["id"] = "ir.slot." + number;
  saved["platform"] = "button";
  saved["name"] = slot.name;
  saved["state_key"] = "ir_slot_" + number;
  saved["icon"] = "mdi:remote";
  JsonObject savedSend = saved.createNestedArray("commands").createNestedObject();
  savedSend["id"] = "send";
  savedSend["action"] = "ir.slot.send";
  savedSend["name"] = "发送";
  savedSend.createNestedArray("parameters");
}
}  // namespace

void Model::appendTelemetry(JsonDocument &d, bool hello) const {
  JsonObject states = d.createNestedObject("component_states");
  JsonObject captureState = states.createNestedObject("ir_capture");
  captureState["value"] = irCaptureActive;
  JsonObject selectedState = states.createNestedObject("ir_selected_slot");
  selectedState["value"] = std::to_string(selectedIrSlot + 1);
  if (haveIrCapture) {
    const auto &slot = irSlots[selectedIrSlot];
    JsonObject signal = states.createNestedObject("ir_signal");
    signal["value"] = lastIrProtocol;
    JsonObject attributes = signal.createNestedObject("attributes");
    attributes["capture_id"] = irCaptureSequence;
    attributes["slot"] = selectedIrSlot + 1;
    attributes["name"] = irSlotName(selectedIrSlot);
    attributes["bits"] = slot.bits;
    attributes["frequency_khz"] = IR_ASSUMED_KHZ;
    attributes["frequency_assumed"] = true;
    JsonArray raw = attributes.createNestedArray("raw");
    for (uint16_t i = 0; i < slot.count; i++)
      raw.add(slot.raw[i]);
  }
  if (!hello)
    return;

  JsonArray capabilities = d.createNestedArray("capabilities");
  capabilities.add("onboard.rgb.set");
  capabilities.add("diagnostics.read");
  capabilities.add("onboard.ir.capture");
  capabilities.add("onboard.ir.send_raw");
  capabilities.add("onboard.ir.send_parsed");
  d["component_model"] = 1;
  JsonArray components = d.createNestedArray("components");
  addCapture(components);
  addSelector(components);
  addSignal(components);
  for (uint8_t i = 0; i < IR_SLOT_COUNT; i++) {
    if (irSlots[i].occupied)
      addSlot(components, i, irSlots[i]);
  }
  d["pairing"] = "manual_preprovisioned";
  d["publish_qos"] = 0;
}
}  // namespace infrared
