// Test double for spectrum-ts and spectrum-ts/providers/imessage (used by test_plugin.py).
const sent = [];
const mkSpace = (id) => ({ id, send: async (b) => {
  if (id === "boom") throw new Error("send failed");
  sent.push(b);
  return { id: `out:${id}:${b.text}` };
} });

export const text = (t) => ({ kind: "text", text: t });

export async function Spectrum(opts) {
  if (opts.projectSecret !== "good") throw new Error("unauthorized");
  return {
    messages: (async function* () {
      yield [mkSpace("chat1"), { id: "m1", direction: "inbound", sender: { id: "+15550001" },
                                 content: { type: "text", text: "hello" } }];
      yield [mkSpace("chat1"), { id: "m2", direction: "outbound", sender: { id: "me" },
                                 content: { type: "text", text: "echo" } }];
      yield [mkSpace("chat2"), { id: "m3", direction: "inbound", sender: { id: "+15550002" },
                                 content: { type: "attachment" } }];
      await new Promise(() => {});
    })(),
  };
}

export const imessage = Object.assign(() => ({
  space: { create: async (phone) => mkSpace("dm:" + phone), get: async (id) => mkSpace(id) },
}), { config: () => ({}) });
