// Photon Spectrum (iMessage) sidecar: bridges spectrum-ts to line-delimited JSON on stdio.
// stdin  <- {"id":N,"op":"send","space":"..","text":".."}
// stdout -> {"type":"ready"} | {"type":"message",...} | {"id":N,"result":..} | {"id":N,"error":".."}
import { createInterface } from "node:readline";

const out = (obj) => process.stdout.write(JSON.stringify(obj) + "\n");
const fail = (msg) => { out({ type: "fatal", error: msg }); process.exit(2); };

export function normalize(space, message) {
  if (!message || (message.direction && message.direction !== "inbound")) return null;
  const content = message.content || {};
  if (content.type !== "text" || !content.text) return null;
  const spaceId = space && space.id || message.space && message.space.id;
  const sender = message.sender && message.sender.id;
  if (!spaceId || !sender) return null;
  return { type: "message", sender: String(sender), chat: String(spaceId),
           text: content.text, id: message.id != null ? String(message.id) : null };
}

async function main() {
  let Spectrum, text, imessage;
  try {
    ({ Spectrum, text } = await import(process.env.PHOTON_SPECTRUM_MODULE || "spectrum-ts"));
    ({ imessage } = await import(process.env.PHOTON_IMESSAGE_MODULE || "spectrum-ts/providers/imessage"));
  } catch (e) {
    fail("spectrum-ts is not installed: run `npm install` in the plugin directory (" + e.message + ")");
  }
  const projectId = process.env.PHOTON_PROJECT_ID;
  const projectSecret = process.env.PHOTON_PROJECT_SECRET;
  if (!projectId || !projectSecret) fail("PHOTON_PROJECT_ID and PHOTON_PROJECT_SECRET are required");
  let app;
  try {
    app = await Spectrum({ projectId, projectSecret, providers: [imessage.config()],
                           options: { flattenGroups: true }, telemetry: false });
  } catch (e) {
    fail("spectrum connect failed: " + e.message);
  }
  const spaces = new Map();
  const resolveSpace = async (id) => {
    if (spaces.has(id)) return spaces.get(id);
    const im = imessage(app);
    const space = /^\+[1-9]\d{6,14}$/.test(id) ? await im.space.create(id) : await im.space.get(id);
    if (!space) throw new Error("unable to resolve space " + id);
    spaces.set(id, space);
    return space;
  };

  const rl = createInterface({ input: process.stdin });
  rl.on("line", async (line) => {
    let req;
    try { req = JSON.parse(line); } catch { return; }
    try {
      if (req.op !== "send") throw new Error("unknown op " + req.op);
      const space = await resolveSpace(req.space);
      const r = await space.send(text(req.text));
      out({ id: req.id, result: r && r.id != null ? String(r.id) : null });
    } catch (e) {
      out({ id: req.id, error: String(e && e.message || e) });
    }
  });
  rl.on("close", () => process.exit(0));
  out({ type: "ready" });

  let backoff = 1000;
  for (;;) {
    try {
      for await (const [space, message] of app.messages) {
        backoff = 1000;
        if (space && space.id) spaces.set(String(space.id), space);
        const ev = normalize(space, message);
        if (ev) out(ev);
      }
    } catch (e) {
      out({ type: "log", level: "warn", message: "photon stream error: " + (e && e.message || e) });
    }
    await new Promise((r) => setTimeout(r, backoff));
    backoff = Math.min(backoff * 2, 30000);
  }
}

main();
