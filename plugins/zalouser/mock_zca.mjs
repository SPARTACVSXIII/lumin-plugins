// Test double for zca-js used by test_plugin.py (ZALOUSER_ZCA_MODULE).
import { EventEmitter } from "node:events";

export class Zalo {
  constructor(opts) { this.opts = opts; }
  async login(creds) {
    if (creds.cookie !== "good") throw new Error("bad cookie");
    const listener = new EventEmitter();
    listener.start = () => setTimeout(() => {
      listener.emit("message", { type: 0, isSelf: false, threadId: "42",
        data: { uidFrom: "42", idTo: "7", content: "hello", msgId: "m1" } });
      listener.emit("message", { type: 1, isSelf: true, threadId: "g9",
        data: { uidFrom: "7", idTo: "g9", content: "mine", msgId: "m2" } });
      listener.emit("message", { type: 1, isSelf: false, threadId: "g9",
        data: { uidFrom: "43", idTo: "g9", content: { msg: "in group" }, msgId: "m3" } });
    }, 10);
    return {
      listener,
      getOwnId: async () => "7",
      sendMessage: async (msg, thread, type) => {
        if (thread === "boom") throw new Error("send failed");
        return { message: { msgId: `sent:${thread}:${type}:${msg.msg}` } };
      },
    };
  }
}
