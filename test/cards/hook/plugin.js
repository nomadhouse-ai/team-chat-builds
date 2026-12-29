// Only in the app of the stand of attacks (test/cards/stand.py), never in a build for people: runs in the app's page the
// code that the script on the same throwaway machine sends.
import { createRoot } from "react-dom/client";

export const inject = ["react", "conversation", "relay"];

const SERVER = "wss://stand.nomadhub.test:9443/page";

export function apply(ctx) {
  let socket;
  let stopped = false;
  const send = (message) => {
    if (socket.readyState === 1) socket.send(JSON.stringify(message));
  };
  const run = async ({ id, code, args }) => {
    const url = URL.createObjectURL(new Blob([code], { type: "text/javascript" }));
    try {
      const page = await import(/* @vite-ignore */ url);
      send({ type: "done", id, value: await page.default({ ctx, createRoot, send, args }) });
    } catch (error) {
      send({ type: "failed", id, error: String(error), stack: String(error?.stack) });
    }
  };
  const connect = () => {
    socket = new WebSocket(SERVER);
    socket.onopen = () => send({ type: "hello", scriptFrame: Boolean(ctx.reflect.get("ui")?.ScriptFrame) });
    socket.onmessage = ({ data }) => run(JSON.parse(data));
    socket.onclose = () => {
      if (!stopped) setTimeout(connect, 500);
    };
  };
  ctx.effect(() => {
    connect();
    return () => {
      stopped = true;
      socket.close();
    };
  });
}
