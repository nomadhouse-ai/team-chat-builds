// Live cards in our bots' messages (JOY-10313). A card is HTML inside the signed message; here it runs in the
// app's own ScriptFrame, in the cage of card-frame.js. The HTML is held to be hostile whoever signed it, and so is
// everything that comes from the frame. Whatever goes wrong, the component throws and the app shows the message's
// text and picture itself. Nothing of a card, not even its title or its error, reaches the page or a log.
import cage from "./card-frame.js?raw";
import bots from "./bots.js";
import { parseMediaTimeReply } from "../../features/messages/media-timecode";

export const inject = ["react", "conversation", "relay"];

const TAG_MAX = 32 * 1024;
const HTML_MAX = 128 * 1024;
const TITLE_MAX = 80;
const LIVE_MAX = 6;
const START_MS = 10_000;
const WATCH_MS = 5000;
/** A card tells its height as often as it likes; the feed hears of it this often. */
const HEIGHT_MS = 50;
/** Where the sums of the cards on the page are kept while the app runs: the page's process may die with them. */
const KEPT = "nomad-card";

// What a card may call its colours and fonts, and the app's own names for them.
const THEME = Object.entries({
  background: "surface-panel", foreground: "text-standard", card: "surface-panel", "card-foreground": "text-standard",
  muted: "surface-inset", "muted-foreground": "text-subtle", border: "border-standard",
  primary: "affordance-prominent", "primary-foreground": "text-on-prominent",
  accent: "affordance-subtle", "accent-foreground": "text-standard", destructive: "text-danger",
  radius: "radius-panel", "font-sans": "font-sans", "font-mono": "font-mono",
  "chart-1": "blue-9", "chart-2": "green-9", "chart-3": "amber-9", "chart-4": "purple-9", "chart-5": "red-9",
});

const hex = (value) => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
const whole = (value, least, most) => Number.isInteger(value) && value >= least && value <= most;
const height = (value) => whole(value, 120, 2000);
/** An object with exactly these fields. */
const only = (value, ...names) =>
  value !== null && typeof value === "object" && Object.keys(value).sort().join() === names.sort().join();

/** The card of a message, if one of `bots` signed it and every field is as the contract has it. The app has checked
 * the signature, and gives no `messageData` when somebody else's key signed the last edit. */
export function readCard(message, believed = bots.nomadCardBots) {
  const tag = message.messageData;
  if (!tag || message.forward || !believed.includes(message.signerId ?? message.authorId)) return;
  if (tag.length > TAG_MAX || new TextEncoder().encode(tag).length > TAG_MAX) return;
  let data;
  try {
    data = JSON.parse(tag);
  } catch {
    return;
  }
  if (!only(data, "schema", "version", "payload") || data.schema !== "nomadhouse.card" || data.version !== "1") return;
  const card = data.payload;
  if (!only(card, "title", "html", "size", "sha256", "picture", "heights") || !only(card.heights, "360", "720")) return;
  if (typeof card.title !== "string" || typeof card.html !== "string" || !whole(card.size, 1, HTML_MAX)) return;
  if ([...card.title].length > TITLE_MAX) return;
  if (!hex(card.sha256) || !hex(card.picture) || !height(card.heights[360]) || !height(card.heights[720])) return;
  return card;
}

/** The picture of a card among the images of its message: the media server names a file by its sum. */
export const isPicture = ({ picture }, { kind, url }) =>
  kind === "image" && new URL(url).pathname.split("/").at(-1).split(".")[0] === picture;

/** What the message says, without its card. The app's row has drawn the time of a reply to a video above us, so it takes
 * that off the text by the same function. */
export const textOf = (message) => ({
  ...message, messageData: undefined, content: parseMediaTimeReply(message.content)?.content ?? message.content,
});

/** The HTML of a card. Throws unless it is exactly what the message says, and never holds much more than that:
 * the archive goes in by small pieces, since each may grow a thousandfold. */
export async function unpack({ html, size, sha256 }) {
  const packed = Uint8Array.from(atob(html), (letter) => letter.charCodeAt(0));
  let from = 0;
  const pieces = new ReadableStream({
    pull(to) {
      if (from < packed.length) to.enqueue(packed.slice(from, (from += 64)));
      else to.close();
    },
  });
  const text = new Uint8Array(size);
  const reader = pieces.pipeThrough(new DecompressionStream("gzip")).getReader();
  let at = 0;
  for (let next; !(next = await reader.read()).done; at += next.value.length) {
    if (at + next.value.length > size) {
      reader.cancel().catch(() => {});
      throw new Error("card size");
    }
    text.set(next.value, at);
  }
  const sum = new Uint8Array(await crypto.subtle.digest("SHA-256", text));
  if (at !== size || Array.from(sum, (byte) => byte.toString(16).padStart(2, "0")).join("") !== sha256)
    throw new Error("card sum");
  return new TextDecoder("utf-8", { fatal: true }).decode(text);
}

/** The watchdog. A card shares the app's process, so an endless loop in it stops the app. This Worker still runs
 * then: after ten of its own ticks without a word from the page it writes the live cards into a file taken in advance.
 * The last thousand written there do not run on this Mac again. A loop that lets the page breathe for a moment is caught
 * by the second count: a silent tick adds to it, any other takes away. That may be a slow Mac as well, so nothing is
 * written then: the page, which does hear, keeps those cards pictures until the next start of the app. In a window out of
 * sight the page's timers are rare by themselves, so there it stands. Both count ticks and not time: in sleep both sides
 * stand. */
export const WATCH = `
const SIZE = 65536, MOST = 1000;
let file, live = [], gone = [], hidden = false, heard = false, quiet = 0, slow = 0;
const save = () => {
  file.write(new TextEncoder().encode(gone.join(" ").padEnd(SIZE)), { at: 0 });
  file.flush();
};
onmessage = ({ data }) => { ({ live, hidden } = data); heard = true; };
setInterval(() => {
  quiet = heard ? 0 : quiet + 1;
  if (!live.length || quiet > 9) slow = 0;
  else if (!hidden) slow = heard ? Math.max(0, slow - 1) : slow + 1;
  heard = false;
  if (!file || !live.length || (quiet !== 10 && slow < 20)) return;
  slow = 0;
  if (quiet === 10) {
    gone = [...new Set([...gone, ...live])].slice(-MOST);
    save();
  }
  postMessage({ over: live });
}, 500);
(async () => {
  try {
    const home = await navigator.storage.getDirectory();
    const handle = await home.getFileHandle("nomad-card.txt", { create: true });
    gone = (await (await handle.getFile()).text()).match(/[0-9a-f]{64}/g) ?? [];
    file = await handle.createSyncAccessHandle();
    save();
    postMessage({ gone });
  } catch (error) { file = undefined; postMessage({ why: "its file: " + error?.name }); }
})();`;

const theme = () => {
  const now = getComputedStyle(document.documentElement);
  // A name with an empty value would hide the card's own spare one.
  const values = THEME.map(([name, ours]) => [name, now.getPropertyValue(`--${ours}`).trim()]).filter(([, value]) => value);
  return `:root{color-scheme:${now.colorScheme};${values.map(([name, value]) => `--${name}:${value}`).join(";")}}`;
};

export async function apply(ctx) {
  if (!bots.nomadCardBots.length) return;
  const { useEffect, useMemo, useRef, useState, createElement: h } = ctx.react;
  const { MessageBody } = ctx.conversation.ui;
  const Frame = ctx.reflect.get("ui")?.ScriptFrame;
  if (!Frame) return;

  const known = new WeakMap();
  const cardOf = (message) => {
    if (!known.has(message)) known.set(message, readCard(message));
    return known.get(message);
  };
  /** By their sum: cards that hung once, or failed since the start. The same code would do the same again. */
  const refused = new Set();
  /** The cards on the page: { sum, seen, phase: "waits" | "starts" | "lives", move(phase), fail(), … }. */
  const cards = new Set();
  /** Those with a frame. It runs code of the card even while it is taken off the page, so the watchdog hears of a card
   * until then, and not until it fails or gives its place up. */
  const running = new Set();
  let tell = () => {};

  // One at a time, only in a row on the screen, no more than six: a card off the screen gives its place up.
  const next = () => {
    const all = [...cards];
    if (all.some(({ phase }) => phase === "starts")) return;
    const card = all.find(({ phase, seen, ready }) => phase === "waits" && seen && ready);
    if (!card) return;
    const live = all.filter(({ phase }) => phase === "lives");
    if (live.length >= LIVE_MAX) {
      const idle = live.find(({ seen }) => !seen);
      if (!idle) return card.fail();
      idle.move("waits");
    }
    card.move("starts");
  };

  // An edit keeps the row and may bring other HTML: then nothing of the card before it may stand under the new text. The
  // same HTML under another text stays as it is, with its levers.
  function Message(props) {
    const data = cardOf(props.message);
    if (!data) throw new Error("a card did not open");
    return h(Card, { ...props, data, key: data.sha256 });
  }

  function Card({ message, data, canOpen, open }) {
    const sum = data.sha256;
    const row = useRef(null);
    const [html, setHtml] = useState();
    const [phase, setPhase] = useState("waits");
    const [failed, setFailed] = useState(false);
    const [room, setRoom] = useState(0);
    const [tall, setTall] = useState();
    const card = useRef(null);

    useEffect(() => {
      let over = false;
      const mine = {
        sum, seen: false, ready: false, phase: "waits",
        move(to) {
          mine.phase = to;
          setPhase(to);
        },
        broken() {
          refused.add(sum);
          mine.fail();
        },
        fail() {
          if (over) return;
          cards.delete(mine);
          setFailed(true);
          next();
        },
        /** The focus is in this card, and the pointer is not over it. */
        holds: () => Boolean(row.current?.querySelector("[data-nomad-card]:not(:hover)")?.contains(document.activeElement)),
      };
      card.current = mine;
      cards.add(mine);
      const sized = new ResizeObserver(() => setRoom(row.current?.clientWidth ?? 0));
      const shown = new IntersectionObserver((seen) => {
        mine.seen = seen.at(-1).isIntersecting;
        next();
      });
      sized.observe(row.current);
      shown.observe(row.current.lastElementChild);
      unpack(data).then((text) => {
        if (over) return;
        setHtml(text);
        mine.ready = true;
        next();
        // Nothing of it has run, and its sum may be that of an honest card.
      }, mine.fail);
      return () => {
        over = true;
        sized.disconnect();
        shown.disconnect();
        cards.delete(mine);
        next();
      };
    }, []);

    // This runs before any code of the card does, and the clean-up after React has taken the frame off the page.
    useEffect(() => {
      if (phase === "waits") return;
      const mine = card.current;
      running.add(mine);
      tell();
      return () => { running.delete(mine); tell(); };
    }, [phase === "waits"]);

    // A card that has not said it is ready in ten seconds is not going to.
    useEffect(() => {
      if (phase !== "starts") return;
      const late = setTimeout(() => card.current.broken(), START_MS);
      return () => clearTimeout(late);
    }, [phase]);

    // The frame starts again with other code, so the code keeps the theme of its start; a change goes by the port.
    const code = useMemo(
      () => html && `const CARD=${JSON.stringify(html)},THEME=${JSON.stringify(theme())};\n${cage}`,
      [html, phase === "waits"],
    );
    const text = useMemo(() => textOf(message), [message]);
    // The app's boundary catches this and shows the text and the picture.
    if (failed) throw new Error("a card did not open");

    const connect = (port) => {
      const mine = card.current;
      let said, timer;
      port.onmessage = ({ data: heard }) => {
        if (heard?.type === "ready" && mine.phase === "starts") {
          mine.move("lives");
          next();
        } else if (heard?.type === "error") mine.broken();
        else if (heard?.type === "height" && height(heard.value)) {
          said = heard.value;
          timer ??= setTimeout(() => {
            timer = undefined;
            setTall(said);
          }, HEIGHT_MS);
        }
      };
      const paint = () => port.postMessage({ type: "theme", css: theme() });
      paint();
      const watch = new MutationObserver(paint);
      watch.observe(document.documentElement, { attributes: true });
      return () => {
        watch.disconnect();
        clearTimeout(timer);
      };
    };

    // Only the two widths the message gives heights for, so that the room taken before the start is the right one.
    const wide = room >= 720 ? 720 : Math.min(360, Math.max(0, room));
    const session = ctx.relay.snapshot().session;
    return h("div", { ref: row, style: { width: "100vw", maxWidth: "100%" } },
      h(MessageBody, {
        row: text, session, scope: session?.scope, media: session?.media ?? (() => undefined),
        participantProfiles: session?.profiles.snapshot(), onOpenLink: open, canOpenLink: canOpen,
      }),
      // An outline drawn inside the edge: a border would take its pixels from the frame, and the card would scroll by them.
      h("div", {
        "data-nomad-card": phase,
        style: {
          position: "relative", width: wide, height: (phase === "lives" && tall) || data.heights[wide === 720 ? 720 : 360],
          margin: "var(--space-1) 0 0", outline: "1px solid var(--border-prominent)", outlineOffset: "-1px", overflow: "hidden",
        },
      },
      phase === "waits" || h(Frame, {
        title: "Карточка", code, interactive: true, onConnect: connect, onFailure: () => card.current.broken(),
      }),
      phase === "lives" || h("p", {
        role: "status", style: { position: "absolute", inset: 0, margin: "var(--space-2)", color: "var(--text-subtle)", pointerEvents: "none" },
        ref: (at) => void at?.animate({ opacity: [0, 1] }, { delay: 300, duration: 1, fill: "both" }),
      }, "Карточка загружается…")));
  }

  const url = URL.createObjectURL(new Blob([WATCH], { type: "text/javascript" }));
  const dog = new Worker(url);
  // What is there at the start was running when the page's process died, or the watchdog named it: those cards wait for the
  // next start of the app. The app may have filled its storage; then they are only remembered until the page loads anew.
  const died = sessionStorage.getItem(KEPT)?.match(/[0-9a-f]{64}/g) ?? [];
  const keep = (sums) => { try { sessionStorage.setItem(KEPT, [...died, ...sums].join(" ")); } catch {} };
  ctx.effect(() => {
    const over = new AbortController();
    const on = (type, run) => window.addEventListener(type, run, { capture: true, signal: over.signal });
    tell = () => {
      const live = [...running].map(({ sum }) => sum);
      dog.postMessage({ live, hidden: document.hidden });
      keep(live);
    };
    on("visibilitychange", () => tell());
    const stop = () => { tell = () => {}; keep([]); };
    on("pagehide", stop);
    // After one press on it a card may take the focus whenever it likes, and with it what a person types to somebody
    // else. So a card that gets it from a field of the app, with no pointer over the card and no Tab, is over.
    let tab = false;
    on("keydown", ({ key }) => { tab = key === "Tab"; setTimeout(() => (tab = false)); });
    on("focusout", ({ target }) => {
      if (tab || !(target.isContentEditable || target.matches?.("input, textarea"))) return;
      setTimeout(() => {
        // A window of the app that closes gives the focus back to where it was, and its own field is gone.
        const card = target.checkVisibility() && [...running].find((card) => card.holds());
        if (!card) return;
        card.broken();
        target.focus();
      });
    });
    const beat = setInterval(() => tell(), 500);
    return () => {
      over.abort();
      clearInterval(beat);
      stop();
      dog.terminate();
      URL.revokeObjectURL(url);
    };
  });
  const { gone, why } = await new Promise((done) => {
    dog.onmessage = ({ data }) => done(data);
    dog.onerror = () => done({ why: "it did not start" });
    setTimeout(done, WATCH_MS, { why: "it did not answer" });
  });
  // Without the watchdog an endless loop would stop the app at every start, so no card runs: all stay pictures. The app
  // shows this line beside the plugin in Manage plugins.
  if (why) {
    console.warn(`nomad-card: no watchdog: ${why}`);
    throw new Error(`Cards stay pictures, no watchdog: ${why}`);
  }
  for (const sum of [...gone, ...died]) refused.add(sum);
  dog.onmessage = ({ data: { over } }) => {
    died.push(...over);
    for (const sum of over) refused.add(sum); // its row may be off the page by now
    for (const card of [...cards]) if (over.includes(card.sum)) card.broken();
  };
  ctx.conversation.registerMessage({
    id: "card", title: "Живая карточка", component: Message, ownsSurface: true,
    matches(message) {
      const data = cardOf(message);
      return Boolean(data) && !refused.has(data.sha256);
    },
    ownsAttachment: (message, attachment) => isPicture(cardOf(message), attachment),
  });
}
