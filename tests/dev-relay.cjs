// Local Cloudflare runtime. Read disposable test credentials via stdin only.
const {Miniflare} = require("../.tools/worker/node_modules/miniflare");
const lines = require("node:readline").createInterface({input:process.stdin});
lines.once("line", async raw => {
  const {cert, key, secret} = JSON.parse(raw);
  const runtime = new Miniflare({
    host:"127.0.0.1", port:0, https:true, httpsKey:key, httpsCert:cert,
    modules:true, scriptPath:"relay/worker.mjs", compatibilityDate:"2025-04-28",
    bindings:{HOST_SECRET:secret}, durableObjects:{LINK:{className:"LinkRoom",useSQLite:true}}
  });
  lines.on("close", () => runtime.dispose());
  console.log((await runtime.ready).origin);
});
