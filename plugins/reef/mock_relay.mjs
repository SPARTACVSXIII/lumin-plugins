// Test-only mock Reef relay. Verifies signed device requests, holds a peer
// identity ("bob") and exposes /test/* control endpoints for test_plugin.py.
// Env: MOCK_IDENTITY (alice's identity.json path), REEF_PROTOCOL_MODULE (optional).
// Prints {"port":N} on stdout once listening.
import { readFileSync } from "node:fs";
import { createServer } from "node:http";

const P = await import(process.env.REEF_PROTOCOL_MODULE || "./reef_protocol.mjs");
const bob = P.generateIdentity();
const inbox = []; // entries for alice
const sent = []; // envelopes alice posted
const acks = [];
let seq = 0;
const nextId = P.createMonotonicUlidFactory();
const alice = () => JSON.parse(readFileSync(process.env.MOCK_IDENTITY, "utf8"));

function verify(req, path, bytes) {
  const ts = Number(req.headers["x-reef-ts"]);
  return (
    req.headers["x-reef-handle"] === "alice" &&
    P.verifyDeviceRequest(
      { method: req.method, path, ts, bodySha256: P.sha256Hex(bytes) },
      req.headers["x-reef-sig"],
      alice().signing.publicKey,
    )
  );
}

function reply(res, code, obj) {
  res.writeHead(code, { "content-type": "application/json" });
  res.end(JSON.stringify(obj));
}

createServer(async (req, res) => {
  const chunks = [];
  for await (const c of req) chunks.push(c);
  const bytes = new Uint8Array(Buffer.concat(chunks));
  const url = req.url;
  const body = bytes.length ? JSON.parse(Buffer.from(bytes).toString("utf8")) : undefined;
  if (url.startsWith("/test/")) {
    if (url === "/test/inject") {
      // bob seals a message to alice; optionally tamper after signing.
      const env = P.seal({
        id: nextId(),
        from: "bob#1",
        to: "alice#1",
        body: { text: body.text },
        recipientEncryptionPublicKey: alice().encryption.publicKey,
        senderSigningSecretKey: bob.signing.secretKey,
      });
      if (body.tamper === "ct") {
        const ct = Buffer.from(env.ct, "base64");
        ct[0] ^= 1;
        env.ct = ct.toString("base64");
      } else if (body.tamper === "ts") {
        env.ts += 1;
      }
      inbox.push({ seq: ++seq, peer: "bob", id: env.id, kind: "message", envelope: env, ts: env.ts });
      return reply(res, 200, { id: env.id });
    }
    if (url === "/test/sent") {
      // bob verifies + decrypts what alice sent.
      const opened = sent.map((env) => {
        try {
          const r = P.open({
            envelope: env,
            self: "bob#1",
            senderSigningPublicKey: alice().signing.publicKey,
            recipientEncryptionSecretKey: bob.encryption.secretKey,
          });
          return { ok: true, text: r.body.text, from: env.from, to: env.to };
        } catch (e) {
          return { ok: false, code: e.code };
        }
      });
      const verifiedAcks = acks.map((a) => ({ id: a.id, status: a.receipt.status, valid: P.verifyReceipt(a.receipt, alice().signing.publicKey) }));
      return reply(res, 200, { opened, acks: verifiedAcks });
    }
    return reply(res, 404, {});
  }
  const path = url;
  if (!verify(req, path, bytes)) return reply(res, 401, { error: "bad signature" });
  if (req.method === "GET" && path === "/v1/friends") {
    return reply(res, 200, {
      friendships: [
        { peer: "bob", status: "active", initiated_by: "bob", vouching_mutual: null, ed25519_pub: bob.signing.publicKey, x25519_pub: bob.encryption.publicKey, key_epoch: 1 },
      ],
    });
  }
  if (req.method === "GET" && path.startsWith("/v1/mail?after=")) {
    const after = Number(path.split("=")[1]);
    const entries = inbox.filter((e) => e.seq > after);
    return reply(res, 200, { entries, cursor: entries.length ? entries.at(-1).seq : after });
  }
  let m;
  if (req.method === "POST" && (m = /^\/v1\/mail\/([^/]+)\/ack$/.exec(path))) {
    acks.push(body);
    return reply(res, 200, { result: "ok" });
  }
  if (req.method === "POST" && (m = /^\/v1\/mail\/([^/]+)$/.exec(path))) {
    sent.push(body);
    return reply(res, 200, { id: body.id, status: "queued" });
  }
  reply(res, 404, { error: "not found" });
}).listen(0, "127.0.0.1", function () {
  process.stdout.write(JSON.stringify({ port: this.address().port }) + "\n");
});
