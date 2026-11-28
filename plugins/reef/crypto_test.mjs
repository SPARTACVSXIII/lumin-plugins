// Crypto round trip against the real @noble primitives (run: node crypto_test.mjs).
import assert from "node:assert/strict";
import * as P from "./reef_protocol.mjs";

const alice = P.generateIdentity();
const bob = P.generateIdentity();
const id = P.createMonotonicUlidFactory()();
const now = Math.floor(Date.now() / 1000);
const env = P.seal({ id, from: "alice#1", to: "bob#1", ts: now, body: { text: "héllo reef" },
  recipientEncryptionPublicKey: bob.encryption.publicKey, senderSigningSecretKey: alice.signing.secretKey });
assert.deepEqual(Object.keys(env), ["v", "id", "from", "to", "ts", "epk", "n", "ct", "sig"]);
const opts = { self: "bob#1", senderSigningPublicKey: alice.signing.publicKey, recipientEncryptionSecretKey: bob.encryption.secretKey };
const r = P.open({ envelope: env, ...opts });
assert.equal(r.body.text, "héllo reef");
assert.equal(r.envelopeHash, P.sha256Hex(P.canonicalBytes(env)));
// deterministic sealing with a fixed rng yields a stable, re-openable envelope
const fixed = (n) => new Uint8Array(n).fill(7);
const e1 = P.seal({ id, from: "alice#1", to: "bob#1", ts: now, body: { text: "x" }, rng: fixed,
  recipientEncryptionPublicKey: bob.encryption.publicKey, senderSigningSecretKey: alice.signing.secretKey });
const e2 = P.seal({ id, from: "alice#1", to: "bob#1", ts: now, body: { text: "x" }, rng: fixed,
  recipientEncryptionPublicKey: bob.encryption.publicKey, senderSigningSecretKey: alice.signing.secretKey });
assert.deepEqual(e1, e2);
assert.equal(P.canonicalJson({ b: 1, a: [true, null, "s"] }), '{"a":[true,null,"s"],"b":1}');
const code = (f) => { try { f(); return "ok"; } catch (e) { return e.code; } };
const flip = (b64) => { const b = Buffer.from(b64, "base64"); b[0] ^= 1; return b.toString("base64"); };
assert.equal(code(() => P.open({ envelope: { ...env, ct: flip(env.ct) }, ...opts })), "bad_signature");
assert.equal(code(() => P.open({ envelope: env, ...opts, senderSigningPublicKey: bob.signing.publicKey })), "bad_signature");
assert.equal(code(() => P.open({ envelope: env, ...opts, senderSigningPublicKey: undefined })), "not_pinned");
assert.equal(code(() => P.open({ envelope: env, ...opts, self: "carol#1" })), "wrong_recipient");
assert.equal(code(() => P.open({ envelope: env, ...opts, recipientEncryptionSecretKey: alice.encryption.secretKey })), "malformed");
assert.equal(code(() => P.open({ envelope: env, ...opts, now: now + 31 * 86400 })), "expired");
const rc = P.signReceipt({ id, bodyHash: P.bodyHash(r.body), auditHead: "0".repeat(64), status: "accepted" }, bob.signing.secretKey);
assert.ok(P.verifyReceipt(rc, bob.signing.publicKey));
assert.ok(!P.verifyReceipt({ ...rc, status: "rejected" }, bob.signing.publicKey));
const req = { method: "GET", path: "/v1/friends", ts: now, bodySha256: P.sha256Hex(new Uint8Array()) };
assert.ok(P.verifyDeviceRequest(req, P.signDeviceRequest(req, alice.signing.secretKey), alice.signing.publicKey));
console.log("reef crypto round trip ok");
