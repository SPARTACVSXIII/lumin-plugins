// Zalo personal-account sidecar: bridges zca-js to line-delimited JSON on stdio.
// stdin  <- {"id":N,"op":"send","thread":"..","group":bool,"text":".."}
// stdout -> {"type":"ready","self":".."} | {"type":"message",...} | {"id":N,"result":..} | {"id":N,"error":".."}
import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";

const out = (obj) => process.stdout.write(JSON.stringify(obj) + "\n");
const fail = (msg) => { out({ type: "fatal", error: msg }); process.exit(2); };

export function normalize(message, selfId) {
  const data = (message && message.data) || {};
  if (message.isSelf) return null;
  const isGroup = message.type === 1;
  const sender = String(data.uidFrom || "");
  const thread = String(isGroup ? data.idTo || message.threadId || "" : data.uidFrom || message.threadId || "");
  const text = typeof data.content === "string" ? data.content
    : data.content && typeof data.content.msg === "string" ? data.content.msg : "";
  if (!sender || !thread || !text || sender === selfId) return null;
  return { type: "message", sender, chat: (isGroup ? "group:" : "user:") + thread,
           text, id: data.msgId ? String(data.msgId) : null };
}

async function main() {
  let mod;
  try {
    mod = await import(process.env.ZALOUSER_ZCA_MODULE || "zca-js");
  } catch (e) {
    fail("zca-js is not installed: run `npm install` in the plugin directory (" + e.message + ")");
  }
  const path = process.env.ZALOUSER_CREDENTIALS;
  if (!path) fail("ZALOUSER_CREDENTIALS is required");
  let creds;
  try {
    creds = JSON.parse(readFileSync(path, "utf8"));
  } catch (e) {
    fail("cannot read ZALOUSER_CREDENTIALS: " + e.message);
  }
  let api;
  try {
    api = await new mod.Zalo({ selfListen: false, logging: false }).login({
      imei: creds.imei, cookie: creds.cookie, userAgent: creds.userAgent,
    });
  } catch (e) {
    fail("zalo login failed: " + e.message);
  }
  const selfId = String((api.getOwnId && (await api.getOwnId())) || "");
  api.listener.on("message", (m) => { const ev = normalize(m, selfId); if (ev) out(ev); });
  api.listener.on("error", (e) => out({ type: "log", level: "warn", message: String(e && e.message || e) }));
  api.listener.on("closed", () => fail("zalo listener closed"));
  api.listener.start();
  out({ type: "ready", self: selfId });

  const rl = createInterface({ input: process.stdin });
  rl.on("line", async (line) => {
    let req;
    try { req = JSON.parse(line); } catch { return; }
    try {
      if (req.op !== "send") throw new Error("unknown op " + req.op);
      const r = await api.sendMessage({ msg: req.text }, req.thread, req.group ? 1 : 0);
      const id = r && (r.message && r.message.msgId || r.msgId);
      out({ id: req.id, result: id != null ? String(id) : null });
    } catch (e) {
      out({ id: req.id, error: String(e && e.message || e) });
    }
  });
  rl.on("close", () => process.exit(0));
}

main();
