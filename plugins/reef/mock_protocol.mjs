// TEST-ONLY stand-in for reef_protocol.mjs, used by test_plugin.py when the
// @noble packages are not installed. It is NOT cryptography: "signatures" are
// sha256(key || message) with public == secret key and "encryption" is base64.
// It exists only so the Python<->sidecar bridging can be tested offline.
import { createHash, randomBytes } from "node:crypto";

export const PROTOCOL = "mock";
const h = (s) => createHash("sha256").update(s).digest("hex");
export class ProtocolError extends Error {
  constructor(code, message = code) {
    super(message);
    this.code = code;
  }
}
export function canonicalJson(v) {
  if (v === null || typeof v !== "object") return JSON.stringify(v);
  if (Array.isArray(v)) return `[${v.map(canonicalJson).join(",")}]`;
  return `{${Object.keys(v).filter((k) => v[k] !== undefined).sort().map((k) => `${JSON.stringify(k)}:${canonicalJson(v[k])}`).join(",")}}`;
}
export const canonicalBytes = (v) => new TextEncoder().encode(canonicalJson(v));
export const sha256Hex = (b) => h(Buffer.from(b));
const key = () => randomBytes(16).toString("hex");
export function generateIdentity() {
  const s = key();
  const e = key();
  return { signing: { publicKey: s, secretKey: s }, encryption: { publicKey: e, secretKey: e } };
}
const sign = (k, v) => h(k + canonicalJson(v));
export const signDeviceRequest = (input, k) => sign(k, input);
export const verifyDeviceRequest = (input, sig, k) => sign(k, input) === sig;
export const fingerprint = (a, b) => h(a + (b || ""));
export function formatHandleEpoch(handle, epoch) {
  return `${handle}#${epoch}`;
}
export function parseHandleEpoch(v) {
  const m = /^([a-z0-9][a-z0-9_-]*)#([1-9][0-9]*)$/i.exec(v);
  if (!m) throw new Error("invalid handle#key_epoch");
  return { handle: m[1], keyEpoch: Number(m[2]) };
}
export function seal(o) {
  const unsigned = { v: 1, id: o.id, from: o.from, to: o.to, ts: Math.floor(Date.now() / 1000), epk: o.recipientEncryptionPublicKey, n: "", ct: Buffer.from(canonicalJson(o.body)).toString("base64") };
  return { ...unsigned, sig: sign(o.senderSigningSecretKey, unsigned) };
}
export function open(o) {
  const { sig, ...unsigned } = o.envelope;
  if (!o.senderSigningPublicKey) throw new ProtocolError("not_pinned");
  if (sign(o.senderSigningPublicKey, unsigned) !== sig) throw new ProtocolError("bad_signature");
  if (o.envelope.to !== o.self) throw new ProtocolError("wrong_recipient");
  const hash = h(canonicalJson(o.envelope));
  const claim = o.claim ? o.claim(parseHandleEpoch(o.envelope.from).handle, o.envelope.id, hash) : "new";
  if (claim === "duplicate") return { claim };
  if (claim === "mismatch") throw new ProtocolError("replayed");
  return { claim: "new", body: JSON.parse(Buffer.from(o.envelope.ct, "base64").toString()), envelopeHash: hash };
}
export const bodyHash = (b) => h(canonicalJson(b));
export const signReceipt = (body, k) => ({ ...body, signature: sign(k, body) });
export function verifyReceipt(r, k) {
  const { signature, ...body } = r;
  return sign(k, body) === signature;
}
export function createMonotonicUlidFactory() {
  let n = 0;
  return () => "01" + String(Date.now()).padStart(14, "0").slice(-14) + String(n++).padStart(10, "0");
}
