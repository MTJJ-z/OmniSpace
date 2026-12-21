const path = require("node:path");

const root = path.join(__dirname, "..", ".frontend");
const rspack = require("node:module").createRequire(path.join(root, "build-scripts/rspack.cjs"))("@rspack/core");
const { createDemoConfig } = require(path.join(root, "build-scripts/rspack.cjs"));
const config = createDemoConfig({ isProdBuild: false, latestBuild: true });
config.output.path = path.join(root, "demo/dist/frontend_latest");
config.devtool = false;
rspack(config, (error, stats) => {
  if (error || stats.hasErrors()) {
    console.error(error || stats.toString("errors-only"));
    process.exitCode = 1;
    return;
  }
  console.log(stats.toString("minimal"));
});

