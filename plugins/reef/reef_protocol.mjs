// Reef v1 protocol primitives: a faithful port of the reference
// extensions/reef/protocol/{encoding,canonical,identity,envelope,receipts,ulid}.ts.
// All cryptography comes from the pinned @noble packages; nothing here is homemade.
import { Buffer } from "node:buffer";
import { gcm } from "@noble/ciphers/aes.js";
import { bytesToHex as hex, utf8ToBytes as utf8 } from "@noble/ciphers/utils.js";
import { ed25519, x25519 } from "@noble/curves/ed25519.js";
import { hkdf } from "@noble/hashes/hkdf.js";
import { sha256 } from "@noble/hashes/sha2.js";
import { randomBytes } from "@noble/hashes/utils.js";

export const PROTOCOL = "noble";

// ---- encoding.ts ----
const decoder = new TextDecoder("utf-8", { fatal: true });
export function decodeUtf8(value) {
  return decoder.decode(value);
}
export function base64url(value) {
  return Buffer.from(value).toString("base64url");
}
export function fromBase64url(value) {
  if (!/^[A-Za-z0-9_-]*$/.test(value) || value.length % 4 === 1) {
    throw new Error("invalid base64url");
  }
  const output = Buffer.from(value, "base64url");
  if (output.toString("base64url") !== value) {
    throw new Error("invalid base64url padding");
  }
  return Uint8Array.from(output);
}
export function base64(value) {
  return Buffer.from(value).toString("base64");
}
export function fromBase64(value) {
  if (
    value.length % 4 !== 0 ||
    !/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(value)
  ) {
    throw new Error("invalid base64");
  }
  const output = Buffer.from(value, "base64");
  if (output.toString("base64") !== value) {
    throw new Error("non-canonical base64");
  }
  return Uint8Array.from(output);
}

// ---- canonical.ts ----
export function canonicalJson(value) {
  if (value === null || typeof value === "boolean" || typeof value === "string") {
    return JSON.stringify(value);
  }
  if (typeof value === "number") {
    if (!Number.isFinite(value)) {
      throw new TypeError("canonical JSON requires finite numbers");
    }
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    return `[${value.map(canonicalJson).join(",")}]`;
  }
  if (typeof value === "object") {
    const entries = Object.keys(value)
      .filter((key) => value[key] !== undefined)
      .toSorted()
      .map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`);
    return `{${entries.join(",")}}`;
  }
  throw new TypeError("unsupported canonical JSON value");
}
export function canonicalBytes(value) {
  return utf8(canonicalJson(value));
}
export function sha256Hex(value) {
  return hex(sha256(value));
}

// ---- identity.ts ----
export function generateIdentity() {
  const signing = ed25519.keygen();
  const encryption = x25519.keygen();
  return {
    signing: { publicKey: base64url(signing.publicKey), secretKey: base64url(signing.secretKey) },
    encryption: {
      publicKey: base64url(encryption.publicKey),
      secretKey: base64url(encryption.secretKey),
    },
  };
}

export function signDeviceRequest(input, signingSecretKey) {
  if (
    !/^[A-Z]+$/.test(input.method) ||
    !input.path.startsWith("/") ||
    !Number.isSafeInteger(input.ts) ||
    input.ts < 0 ||
    !/^[0-9a-f]{64}$/.test(input.bodySha256)
  ) {
    throw new Error("invalid device request signature input");
  }
  return base64url(ed25519.sign(canonicalBytes(input), fromBase64url(signingSecretKey)));
}

export function verifyDeviceRequest(input, signature, signingPublicKey) {
  try {
    return ed25519.verify(fromBase64url(signature), canonicalBytes(input), fromBase64url(signingPublicKey));
  } catch {
    return false;
  }
}

export function fingerprint(ed25519PublicKey, x25519PublicKey) {
  const material = x25519PublicKey
    ? canonicalBytes({ ed25519: ed25519PublicKey, x25519: x25519PublicKey })
    : fromBase64url(ed25519PublicKey);
  return sha256Hex(material);
}

export function formatHandleEpoch(handle, keyEpoch) {
  if (
    !/^[a-z0-9](?:[a-z0-9_-]{0,62})$/i.test(handle) ||
    !Number.isSafeInteger(keyEpoch) ||
    keyEpoch < 1
  ) {
    throw new Error("invalid handle or key epoch");
  }
  return `${handle}#${keyEpoch}`;
}

export function parseHandleEpoch(value) {
  const match = /^([a-z0-9](?:[a-z0-9_-]{0,62}))#([1-9][0-9]*)$/i.exec(value);
  if (!match) {
    throw new Error("invalid handle#key_epoch");
  }
  const keyEpoch = Number(match[2]);
  if (!Number.isSafeInteger(keyEpoch)) {
    throw new Error("invalid key epoch");
  }
  return { handle: match[1], keyEpoch };
}

// ---- envelope.ts ----
export class ProtocolError extends Error {
  constructor(code, message = code) {
    super(message);
    this.code = code;
    this.name = "ProtocolError";
  }
}

export const REEF_MAX_PLAINTEXT_BYTES = 32 * 1024;
const MAX_CIPHERTEXT_BASE64 = 44_752;
const MAX_ENVELOPE_BYTES = 48 * 1024;
export const REEF_ENVELOPE_MAX_AGE_SECONDS = 30 * 24 * 60 * 60;
const HKDF_INFO = utf8("reef-v1");
const ULID_PATTERN = /^[0-7][0-9A-HJKMNP-TV-Z]{25}$/;

export function seal(options) {
  validateEnvelopeMetadata(options.id, options.from, options.to, options.ts ?? Math.floor(Date.now() / 1000));
  validateMessageBody(options.body);
  const plaintext = canonicalBytes(options.body);
  if (plaintext.length > REEF_MAX_PLAINTEXT_BYTES) {
    throw new ProtocolError("too_large");
  }
  const ephemeral = x25519.keygen((options.rng ?? randomBytes)(32));
  const shared = x25519.getSharedSecret(ephemeral.secretKey, decodeKey(options.recipientEncryptionPublicKey));
  const key = hkdf(sha256, shared, undefined, HKDF_INFO, 32);
  const nonce = (options.rng ?? randomBytes)(12);
  if (nonce.length !== 12) {
    throw new ProtocolError("malformed", "rng returned invalid nonce");
  }
  const unsigned = {
    v: 1,
    id: options.id,
    from: options.from,
    to: options.to,
    ts: options.ts ?? Math.floor(Date.now() / 1000),
    epk: base64(ephemeral.publicKey),
    n: base64(nonce),
    ct: base64(gcm(key, nonce).encrypt(plaintext)),
  };
  return {
    ...unsigned,
    sig: base64(ed25519.sign(canonicalBytes(unsigned), decodeKey(options.senderSigningSecretKey))),
  };
}

// Synchronous counterpart of openClaimed(): same checks in the same order
// (shape -> pinned key -> signature -> version/metadata -> recipient -> replay
// -> freshness -> decrypt). `claim(peer, id, hash)` returns "new"|"duplicate"|
// "mismatch"; `release(peer, id)` undoes a claim on failure.
export function open(options) {
  const envelope = validateEnvelope(options.envelope);
  if (!options.senderSigningPublicKey) {
    throw new ProtocolError("not_pinned");
  }
  const { sig, ...unsigned } = envelope;
  let validSignature = false;
  try {
    validSignature = ed25519.verify(fromBase64(sig), canonicalBytes(unsigned), decodeKey(options.senderSigningPublicKey));
  } catch {}
  if (!validSignature) {
    throw new ProtocolError("bad_signature");
  }
  if (envelope.v !== 1) {
    throw new ProtocolError("malformed");
  }
  validateEnvelopeMetadata(envelope.id, envelope.from, envelope.to, envelope.ts);
  if (envelope.to !== options.self) {
    throw new ProtocolError("wrong_recipient");
  }
  const peer = parseHandleEpoch(envelope.from).handle;
  const hash = sha256Hex(canonicalBytes(envelope));
  const claim = options.claim ? options.claim(peer, envelope.id, hash) : "new";
  if (claim === "mismatch") {
    throw new ProtocolError("replayed", "replay id binding mismatch");
  }
  if (claim === "duplicate") {
    return { claim };
  }
  try {
    const now = options.now ?? Math.floor(Date.now() / 1000);
    const maxAge = options.maxAgeSeconds ?? REEF_ENVELOPE_MAX_AGE_SECONDS;
    const maxFutureSkew = options.maxFutureSkewSeconds ?? 300;
    if (envelope.ts > now + maxFutureSkew || envelope.ts < now - maxAge) {
      throw new ProtocolError("expired");
    }
    const shared = x25519.getSharedSecret(decodeKey(options.recipientEncryptionSecretKey), fromBase64(envelope.epk));
    const key = hkdf(sha256, shared, undefined, HKDF_INFO, 32);
    const plaintext = gcm(key, fromBase64(envelope.n)).decrypt(fromBase64(envelope.ct));
    if (plaintext.length > REEF_MAX_PLAINTEXT_BYTES) {
      throw new ProtocolError("too_large");
    }
    const body = JSON.parse(decodeUtf8(plaintext));
    validateMessageBody(body);
    return { claim: "new", body, envelopeHash: hash };
  } catch (error) {
    if (options.release) options.release(peer, envelope.id);
    if (error instanceof ProtocolError) {
      throw error;
    }
    throw new ProtocolError("malformed");
  }
}

export function bodyHash(body) {
  return sha256Hex(canonicalBytes(body));
}

function decodeKey(value) {
  const key = fromBase64url(value);
  if (key.length !== 32) {
    throw new ProtocolError("malformed", "invalid key length");
  }
  return key;
}

export function validateEnvelopeMetadata(id, from, to, ts) {
  if (!ULID_PATTERN.test(id) || !Number.isSafeInteger(ts) || ts < 0) {
    throw new ProtocolError("malformed", "invalid envelope metadata");
  }
  try {
    parseHandleEpoch(from);
    parseHandleEpoch(to);
  } catch {
    throw new ProtocolError("malformed", "invalid envelope metadata");
  }
}

export function validateMessageBody(value) {
  if (!isExactObject(value, ["text", "replyTo", "thread"])) {
    throw new ProtocolError("malformed", "invalid body");
  }
  if (
    typeof value.text !== "string" ||
    (value.replyTo !== undefined && typeof value.replyTo !== "string") ||
    (value.thread !== undefined && typeof value.thread !== "string")
  ) {
    throw new ProtocolError("malformed", "invalid body");
  }
  if (
    (value.replyTo !== undefined && !ULID_PATTERN.test(value.replyTo)) ||
    (value.thread !== undefined && !ULID_PATTERN.test(value.thread))
  ) {
    throw new ProtocolError("malformed", "invalid body identifier");
  }
  for (const field of [value.text, value.replyTo, value.thread]) {
    if (field !== undefined && decodeUtf8(utf8(field)) !== field) {
      throw new ProtocolError("malformed", "invalid UTF-8 body");
    }
  }
}

function validateEnvelope(value) {
  if (!isExactObject(value, ["v", "id", "from", "to", "ts", "epk", "n", "ct", "sig"])) {
    throw new ProtocolError("malformed");
  }
  if (
    typeof value.v !== "number" ||
    typeof value.id !== "string" ||
    typeof value.from !== "string" ||
    typeof value.to !== "string" ||
    !Number.isSafeInteger(value.ts) ||
    typeof value.epk !== "string" ||
    typeof value.n !== "string" ||
    typeof value.ct !== "string" ||
    typeof value.sig !== "string"
  ) {
    throw new ProtocolError("malformed");
  }
  if (value.id.length !== 26) {
    throw new ProtocolError("malformed", "invalid envelope id length");
  }
  if (
    value.from.length > 80 ||
    value.to.length > 80 ||
    value.epk.length > 46 ||
    value.n.length > 18 ||
    value.sig.length > 90 ||
    value.ct.length > MAX_CIPHERTEXT_BASE64
  ) {
    throw new ProtocolError("too_large");
  }
  try {
    if (fromBase64(value.epk).length !== 32 || fromBase64(value.n).length !== 12 || fromBase64(value.sig).length !== 64) {
      throw new Error();
    }
    fromBase64(value.ct);
  } catch {
    throw new ProtocolError("malformed");
  }
  if (canonicalBytes(value).length > MAX_ENVELOPE_BYTES) {
    throw new ProtocolError("too_large");
  }
  return value;
}

function isExactObject(value, keys) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return false;
  }
  return (
    Object.keys(value).every((key) => keys.includes(key)) &&
    keys.every((key) => key in value || ["replyTo", "thread"].includes(key))
  );
}

// ---- receipts.ts ----
export function signReceipt(body, recipientSigningSecretKey) {
  if (
    !ULID_PATTERN.test(body.id) ||
    !/^[0-9a-f]{64}$/.test(body.bodyHash) ||
    !/^[0-9a-f]{64}$/.test(body.auditHead) ||
    (body.status !== "accepted" && body.status !== "rejected")
  ) {
    throw new Error("invalid receipt body");
  }
  return {
    ...body,
    signature: base64(ed25519.sign(canonicalBytes(body), fromBase64url(recipientSigningSecretKey))),
  };
}

export function verifyReceipt(receipt, recipientSigningPublicKey) {
  try {
    const { signature, ...body } = receipt;
    return ed25519.verify(fromBase64(signature), canonicalBytes(body), fromBase64url(recipientSigningPublicKey));
  } catch {
    return false;
  }
}

// ---- ulid.ts ----
const CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
export function createMonotonicUlidFactory(clock = Date.now, rng = randomBytes) {
  let lastTime = -1;
  let randomness = new Uint8Array(10);
  return () => {
    const now = Math.floor(clock());
    if (!Number.isSafeInteger(now) || now < 0 || now > 0xffffffffffff) {
      throw new Error("invalid ULID clock");
    }
    if (now > lastTime) {
      randomness = rng(10).slice();
      lastTime = now;
    } else {
      for (let i = randomness.length - 1; i >= 0; i--) {
        randomness[i] = (randomness[i] + 1) & 0xff;
        if (randomness[i] !== 0) break;
        if (i === 0) throw new Error("ULID monotonic overflow");
      }
    }
    return encodeCrockford(BigInt(lastTime), 10) + encodeRandom(randomness);
  };
}
function encodeCrockford(input, length) {
  let value = input;
  let output = "";
  for (let index = 0; index < length; index++) {
    output = CROCKFORD[Number(value & 31n)] + output;
    value >>= 5n;
  }
  return output;
}
function encodeRandom(bytes) {
  let value = 0n;
  for (const byte of bytes) {
    value = (value << 8n) | BigInt(byte);
  }
  return encodeCrockford(value, 16);
}
