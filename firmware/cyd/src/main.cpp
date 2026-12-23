#ifdef CYD_SELFTEST
#include "diagnostics/selftest.h"
namespace app = diagnostics;
#else
#include "gateway/gateway.h"
namespace app = gateway;
#endif

void setup() { app::begin(); }
void loop() { app::tick(); }
