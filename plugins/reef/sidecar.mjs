// Reef sidecar: Reef v1 relay client bridged to line-delimited JSON on stdio.
// stdin  <- {"id":N,"op":"send","peer":"..","text":"..","thread"?:"..","replyTo"?:".."}
// stdout -> {"type":"ready",...} | {"type":"message",...} | {"type":"rejected",...}
//           | {"type":"log",...} | {"type":"fatal","error":".."} | {"id":N,"result"|"error":..}
import { chmodSync, existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { createInterface } from "node:readline";

const out = (obj) => process.stdout.write(JSON.stringify(obj) + "\n");
const log = (message, level = "info") => out({ type: "log", level, message });

let P;
try {
  P = await import(process.env.REEF_PROTOCOL_MODULE || "./reef_protocol.mjs");
} catch (e) {
  out({
    type: "fatal",
    error: `reef: @noble crypto packages are missing (${e.code || e.message}); run \`npm install\` in the plugin directory`,
  });
  process.exit(1);
}

const relayUrl = (process.env.REEF_RELAY_URL || "").replace(/\/+$/, "");
const handle = process.env.REEF_HANDLE || "";
const keyEpoch = Number(process.env.REEF_KEY_EPOCH || "1");
const dataDir = process.env.LUMIN_PLUGIN_DATA || "";
const pollMs = Number(process.env.REEF_POLL_MS || "5000");
const useWs = process.env.REEF_WS !== "0" && typeof globalThis.WebSocket === "function";
if (!relayUrl || !handle || !dataDir) {
  out({ type: "fatal", error: "reef: REEF_RELAY_URL, REEF_HANDLE and LUMIN_PLUGIN_DATA are required" });
  process.exit(1);
}
let self;
try {
  self = P.formatHandleEpoch(handle, keyEpoch);
} catch (e) {
  out({ type: "fatal", error: `reef: ${e.message}` });
  process.exit(1);
}

// ---- private state (0600 files in the plugin data dir) ----
mkdirSync(dataDir, { recursive: true, mode: 0o700 });
const file = (name) => join(dataDir, name);
function readJson(name, fallback) {
  try {
    return JSON.parse(readFileSync(file(name), "utf8"));
  } catch {
    return fallback;
  }
}
function writeJson(name, value) {
  const tmp = file(name + ".tmp");
  writeFileSync(tmp, JSON.stringify(value, null, 2), { mode: 0o600 });
  chmodSync(tmp, 0o600);
  renameSync(tmp, file(name));
}

let keys = readJson("identity.json", null);
if (!keys?.signing?.secretKey || !keys?.encryption?.secretKey) {
  if (existsSync(file("identity.json"))) {
    out({ type: "fatal", error: "reef: identity.json is corrupt; refusing to overwrite it" });
    process.exit(1);
  }
  keys = P.generateIdentity();
  writeJson("identity.json", keys);
  log("reef: generated a new identity (identity.json, mode 0600)");
}
chmodSync(file("identity.json"), 0o600);

const state = readJson("state.json", { cursor: 0, auditHead: "0".repeat(64), seen: {} });
const pins = readJson("peers.json", {}); // peer -> {ed25519_pub, x25519_pub, key_epoch}
const saveState = () => writeJson("state.json", state);

// ---- relay API (signed device requests, as the reference transport) ----
let lastTs = 0;
function auth(method, path, bytes) {
  const ts = Math.max(Math.floor(Date.now() / 1000), lastTs + 1);
  lastTs = ts;
  const signature = P.signDeviceRequest(
    { method: method.toUpperCase(), path, ts, bodySha256: P.sha256Hex(bytes) },
    keys.signing.secretKey,
  );
  return { ts, signature };
}

async function signed(method, path, body) {
  const bytes = body === undefined ? new Uint8Array() : new TextEncoder().encode(JSON.stringify(body));
  const a = auth(method, path, bytes);
  const headers = { "x-reef-handle": handle, "x-reef-ts": String(a.ts), "x-reef-sig": a.signature };
  if (bytes.length) headers["content-type"] = "application/json";
  const res = await fetch(relayUrl + path, {
    method,
    headers,
    ...(bytes.length ? { body: bytes } : {}),
    signal: AbortSignal.timeout(15000),
  });
  const text = await res.text();
  if (!res.ok) throw new Error(`relay ${method} ${path.split("?")[0]} -> HTTP ${res.status}`);
  return text ? JSON.parse(text) : undefined;
}

// Friends: keys are pinned on first sight; a later key change is refused.
async function refreshFriends() {
  const { friendships = [] } = (await signed("GET", "/v1/friends")) || {};
  let changed = false;
  for (const f of friendships) {
    if (f.status !== "active") continue;
    const pin = pins[f.peer];
    if (!pin) {
      pins[f.peer] = { ed25519_pub: f.ed25519_pub, x25519_pub: f.x25519_pub, key_epoch: f.key_epoch };
      changed = true;
      log(`reef: pinned @${f.peer} fingerprint ${P.fingerprint(f.ed25519_pub, f.x25519_pub)}`);
    } else if (pin.ed25519_pub !== f.ed25519_pub || pin.x25519_pub !== f.x25519_pub || pin.key_epoch !== f.key_epoch) {
      log(`reef: @${f.peer} keys changed on the relay; keeping the old pin (remove it from peers.json to re-pin)`, "warn");
    }
  }
  if (changed) writeJson("peers.json", pins);
}

async function peerPin(peer) {
  if (!pins[peer]) await refreshFriends();
  return pins[peer];
}

// ---- inbound ----
async function processEntry(entry) {
  if (!entry || typeof entry.seq !== "number" || entry.seq <= state.cursor) return;
  try {
    if (entry.kind === "receipt") {
      const pin = await peerPin(entry.peer);
      const ok = pin && entry.receipt && P.verifyReceipt(entry.receipt, pin.ed25519_pub);
      log(`reef: receipt from @${entry.peer} for ${entry.receipt?.id}: ${ok ? entry.receipt.status : "INVALID signature"}`, ok ? "info" : "warn");
    } else if (entry.kind === "message") {
      await processMessage(entry);
    }
  } catch (e) {
    log(`reef: entry ${entry.seq} failed: ${e.message}`, "warn");
  }
  state.cursor = entry.seq;
  saveState();
}

async function processMessage(entry) {
  const pin = await peerPin(entry.peer);
  let result;
  try {
    let from;
    try {
      from = P.parseHandleEpoch(entry.envelope?.from ?? "");
    } catch {
      throw new P.ProtocolError("malformed");
    }
    if (from.handle !== entry.peer) throw new P.ProtocolError("malformed", "sender does not match relay peer");
    if (pin && from.keyEpoch !== pin.key_epoch) throw new P.ProtocolError("not_pinned", "stale sender key epoch");
    // open() verifies the Ed25519 signature before anything else is trusted.
    result = P.open({
      envelope: entry.envelope,
      self,
      senderSigningPublicKey: pin?.ed25519_pub,
      recipientEncryptionSecretKey: keys.encryption.secretKey,
      claim: (peer, id, hash) => {
        const prev = state.seen[`${peer}/${id}`];
        if (prev === undefined) {
          state.seen[`${peer}/${id}`] = hash;
          return "new";
        }
        return prev === hash ? "duplicate" : "mismatch";
      },
      release: (peer, id) => {
        delete state.seen[`${peer}/${id}`];
      },
    });
  } catch (e) {
    const code = e.code || "malformed";
    log(`reef: rejected message ${entry.id} from @${entry.peer}: ${code}`, "warn");
    out({ type: "rejected", peer: entry.peer, id: entry.id, code });
    return;
  }
  if (result.claim === "duplicate") return;
  const bodyHash = P.bodyHash(result.body);
  state.auditHead = P.sha256Hex(P.canonicalBytes({ prev: state.auditHead, envelope: result.envelopeHash }));
  out({
    type: "message",
    sender: entry.peer,
    id: entry.envelope.id,
    text: result.body.text,
    ...(result.body.thread ? { thread: result.body.thread } : {}),
    ...(result.body.replyTo ? { replyTo: result.body.replyTo } : {}),
  });
  try {
    const receipt = P.signReceipt(
      { id: entry.envelope.id, bodyHash, auditHead: state.auditHead, status: "accepted" },
      keys.signing.secretKey,
    );
    await signed("POST", `/v1/mail/${encodeURIComponent(entry.peer)}/ack`, { id: entry.envelope.id, receipt });
  } catch (e) {
    log(`reef: ack for ${entry.envelope.id} failed: ${e.message}`, "warn");
  }
}

let draining = Promise.resolve();
function drain() {
  draining = draining.then(async () => {
    for (;;) {
      const { entries = [], cursor } = (await signed("GET", `/v1/mail?after=${state.cursor}`)) || {};
      for (const entry of entries.toSorted((a, b) => a.seq - b.seq)) await processEntry(entry);
      if (!entries.length || cursor === undefined || cursor <= state.cursor) break;
    }
  }).catch((e) => log(`reef: pull failed: ${e.message}`, "warn"));
  return draining;
}

function connectWs() {
  const path = "/v1/mail/ws";
  const a = auth("GET", path, new Uint8Array());
  const url = new URL(path, relayUrl + "/");
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  url.searchParams.set("handle", handle);
  url.searchParams.set("ts", String(a.ts));
  url.searchParams.set("sig", a.signature);
  const ws = new WebSocket(url.toString());
  let ping;
  ws.addEventListener("open", () => {
    log("reef: inbox websocket connected");
    ping = setInterval(() => ws.readyState === 1 && ws.send("ping"), 30000);
    drain();
  });
  ws.addEventListener("message", (ev) => {
    if (String(ev.data) === "pong") return;
    try {
      const frame = JSON.parse(String(ev.data));
      if (frame.type === "entry" && frame.entry) draining = draining.then(() => processEntry(frame.entry));
    } catch {}
  });
  ws.addEventListener("close", () => {
    clearInterval(ping);
    setTimeout(connectWs, 5000).unref();
  });
  ws.addEventListener("error", () => {});
}

// ---- outbound ----
const nextId = P.createMonotonicUlidFactory();
async function send({ peer, text, thread, replyTo }) {
  const name = String(peer || "").replace(/^@/, "");
  const pin = await peerPin(name);
  if (!pin) throw new Error(`reef: @${name} is not an active friend`);
  const envelope = P.seal({
    id: nextId(),
    from: self,
    to: P.formatHandleEpoch(name, pin.key_epoch),
    body: { text, ...(thread ? { thread } : {}), ...(replyTo ? { replyTo } : {}) },
    recipientEncryptionPublicKey: pin.x25519_pub,
    senderSigningSecretKey: keys.signing.secretKey,
  });
  const res = await signed("POST", `/v1/mail/${encodeURIComponent(name)}`, envelope);
  return { id: envelope.id, status: res?.status ?? "sent" };
}

createInterface({ input: process.stdin }).on("line", async (line) => {
  let msg;
  try {
    msg = JSON.parse(line);
  } catch {
    return;
  }
  try {
    if (msg.op !== "send") throw new Error(`unknown op ${msg.op}`);
    out({ id: msg.id, result: await send(msg) });
  } catch (e) {
    out({ id: msg.id, error: String(e?.message ?? e) });
  }
});
process.stdin.on("end", () => process.exit(0));

try {
  await refreshFriends();
} catch (e) {
  out({ type: "fatal", error: `reef: cannot reach relay ${relayUrl}: ${e.message}` });
  process.exit(1);
}
out({
  type: "ready",
  self,
  ed25519_pub: keys.signing.publicKey,
  x25519_pub: keys.encryption.publicKey,
  fingerprint: P.fingerprint(keys.signing.publicKey, keys.encryption.publicKey),
});
await drain();
if (useWs) connectWs();
setInterval(drain, pollMs).unref?.();
setInterval(() => {}, 1 << 30);
