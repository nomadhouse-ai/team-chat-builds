// Tests of the live card plugin that need no app: whom it believes, how it unpacks, what the watchdog writes.
// The rest runs in the real app on a throwaway machine: test/cards/stand.py. Started by test/mac.test.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import { gzipSync } from "node:zlib";

const source = readFileSync(new URL("../mac/files/src/bundled/nomad-card/plugin.js", import.meta.url), "utf8");
const BOT = "a".repeat(64), OTHER = "b".repeat(64);
/** The plugin with these bots. The app's bundler reads its imports; here they stand for an empty cage, the list, and the
 * app's function that takes a time off the text of a reply to a video. */
const plugin = (bots) => {
  const lines = { cage: '""', bots: JSON.stringify({ nomadCardBots: bots }),
    "{ parseMediaTimeReply }": "{ parseMediaTimeReply: (text) => text.startsWith('[01:23] ') ? { content: text.slice(8) } : undefined }" };
  const alone = source.replace(/^import (.+) from .*$/gm, (_, name) => `const ${name} = ${lines[name]};`);
  return import(`data:text/javascript;base64,${Buffer.from(alone).toString("base64")}`);
};
const { readCard, unpack, WATCH, apply, textOf } = await plugin([]);
const sum = (bytes) => createHash("sha256").update(bytes).digest("hex");
const payload = (html = "<p>Sample</p>", more) => ({
  title: "Sample", html: gzipSync(html).toString("base64"), size: Buffer.byteLength(html), sha256: sum(html),
  picture: "c".repeat(64), heights: { 360: 400, 720: 300 }, ...more,
});
const message = (card = payload(), more, tag) => ({
  authorId: BOT, messageData: JSON.stringify({ schema: "nomadhouse.card", version: "1", payload: card, ...tag }), ...more,
});
const read = (one) => readCard(one, [BOT]);

test("a card of our bot, and nobody else's (S-701, S-715)", () => {
  assert.deepEqual(read(message()), payload());
  assert.ok(read(message(undefined, { authorId: OTHER, signerId: BOT })));
  const none = {
    "an empty list": () => readCard(message(), []),
    "another key": () => read(message(undefined, { authorId: OTHER, isAgent: true, role: "bot" })),
    "our bot's name over another's signature": () => read(message(undefined, { signerId: OTHER })),
    "a forwarded message": () => read(message(undefined, { forward: { authorId: BOT } })),
    "no tag: the app gives none after another key's edit": () => read({ authorId: BOT }),
  };
  for (const [name, ask] of Object.entries(none)) assert.equal(ask(), undefined, name);
});

test("only the form of the contract, to a field (S-701, S-709)", () => {
  for (const [name, card, tag] of [
    ["another version", undefined, { version: "2" }], ["the version as a number", undefined, { version: 1 }],
    ["another schema", undefined, { schema: "x" }], ["a field beside the payload", undefined, { more: 1 }],
    ["no payload", undefined, { payload: null }], ["a list", undefined, { payload: [] }],
    ["a field more", payload(undefined, { open: true })], ["a field less", payload(undefined, { title: undefined })],
    ["a height as text", payload(undefined, { heights: { 360: "400", 720: 300 } })],
    ["a height too low", payload(undefined, { heights: { 360: 119, 720: 300 } })],
    ["a height too high", payload(undefined, { heights: { 360: 400, 720: 2001 } })],
    ["a height in parts", payload(undefined, { heights: { 360: 400.5, 720: 300 } })],
    ["a third height", payload(undefined, { heights: { 360: 400, 720: 300, 900: 300 } })],
    ["a sum in capitals", payload(undefined, { sha256: "A".repeat(64) })],
    ["a picture by address", payload(undefined, { picture: "https://example.com/a.png" })],
    ["a size over the limit", payload(undefined, { size: 128 * 1024 + 1 })],
    ["no size", payload(undefined, { size: 0 })], ["a title of 81 letters", payload(undefined, { title: "t".repeat(81) })],
  ]) assert.equal(read(message(card, {}, tag)), undefined, name);
  assert.equal(read({ authorId: BOT, messageData: "{" }), undefined, "not JSON");
  assert.ok(read(message(payload(undefined, { title: "🍋".repeat(80) }))), "a title of 80 letters, as the bridge counts them");
  assert.ok(read(message(payload(undefined, { html: "t".repeat(31_000) }))), "a tag near its limit");
  assert.equal(read(message(payload(undefined, { html: "t".repeat(32_768) }))), undefined, "a tag over 32 KB");
  assert.equal(read(message(payload(undefined, { html: "ж".repeat(17_000) }))), undefined, "over 32 KB in bytes only");
  const long = "x".repeat(1 << 20), parse = JSON.parse;
  JSON.parse = () => assert.fail("a tag of 1 MB was read");
  try {
    assert.equal(read({ authorId: BOT, messageData: long }), undefined);
  } finally {
    JSON.parse = parse;
  }
});

test("the HTML comes out whole, or not at all (S-701, S-702)", async () => {
  const html = "<p>Число ≤ 5</p>\n".repeat(7000).slice(0, 60_000);
  assert.equal(await unpack(payload(html)), html);
  const good = payload(), packed = Buffer.from(good.html, "base64");
  for (const [name, card] of Object.entries({
    "another sum": { ...good, sha256: sum("x") }, "said shorter": { ...good, size: good.size - 1 },
    "said longer": { ...good, size: good.size + 1 }, "cut": { ...good, html: packed.subarray(0, -9).toString("base64") },
    "not base64": { ...good, html: "<p>" }, "not gzip": { ...good, html: Buffer.from("plain").toString("base64") },
    "a tail": { ...good, html: Buffer.concat([packed, packed]).toString("base64") },
    "not UTF-8": payload(Buffer.from([0xff, 0xfe, 0xfd])),
  })) await assert.rejects(unpack(card), undefined, name);
});

test("a bomb is dropped long before it is unpacked (S-702)", async () => {
  // 24 KB of the tag that hold 17 MB: gzip gives a thousandfold at most.
  const bomb = gzipSync(Buffer.alloc(17 << 20)).toString("base64");
  assert.ok(bomb.length < 24 * 1024);
  let out = 0;
  const Real = globalThis.DecompressionStream;
  globalThis.DecompressionStream = class {
    constructor(kind) {
      const { readable, writable } = new Real(kind);
      this.writable = writable;
      this.readable = readable.pipeThrough(new TransformStream({ transform(piece, to) { out += piece.length; to.enqueue(piece); } }));
    }
  };
  try {
    await assert.rejects(unpack({ html: bomb, size: 128 * 1024, sha256: sum("") }), /card size/);
    await new Promise((done) => setTimeout(done, 50));
  } finally {
    globalThis.DecompressionStream = Real;
  }
  assert.ok(out < 1 << 20, `${out} bytes came out`);
});

/** The watchdog's Worker with a file of our own and ticks by hand. */
async function watchdog({ old = "", refuse } = {}) {
  const said = [], disk = { text: old, writes: 0 };
  let tick;
  const box = vm.createContext({
    TextEncoder, setInterval: (run) => void (tick = run), postMessage: (message) => said.push(message),
    navigator: { storage: { async getDirectory() {
      if (refuse === "folder") throw new TypeError("no");
      return { getFileHandle: async () => ({
        getFile: async () => ({ text: async () => disk.text }),
        async createSyncAccessHandle() {
          if (refuse === "file") throw new TypeError("held by another");
          return { flush() {}, write(bytes, { at }) { assert.equal(at, 0); disk.text = new TextDecoder().decode(bytes); disk.writes++; } };
        },
      }) };
    } } },
  });
  vm.runInContext(WATCH, box);
  await new Promise((done) => setTimeout(done, 5));
  return { said, disk, listed: () => disk.text.match(/[0-9a-f]{64}/g) ?? [], live: (...live) => box.onmessage({ data: { live, hidden: false } }),
    out: (...live) => box.onmessage({ data: { live, hidden: true } }),
    over: () => JSON.parse(JSON.stringify(said.filter((one) => one.over).map(({ over }) => over))),
    ticks: (count) => { for (let i = 0; i < count; i++) tick(); } };
}

test("the watchdog writes the live cards after ten ticks of silence, once (S-710)", async () => {
  const [one, two, before] = ["1", "2", "3"].map((digit) => digit.repeat(64));
  const dog = await watchdog({ old: before });
  assert.deepEqual(JSON.parse(JSON.stringify(dog.said)), [{ gone: [before] }]);
  assert.equal(dog.disk.text.length, 65536, "the room is taken before it is needed");
  dog.live(one, two);
  dog.ticks(10); // the first of them has heard a word: less than five seconds of silence
  dog.live(one, two);
  dog.ticks(10);
  assert.deepEqual(dog.listed(), [before], "a page busy for a while is not stuck");
  const writes = dog.disk.writes;
  dog.ticks(100);
  assert.deepEqual(dog.listed(), [before, one, two]);
  assert.equal(dog.disk.writes, writes + 1);
  assert.equal(dog.disk.text.length, 65536);
});

test("a page that breathes at times: the page is told to stop its cards, nothing is written (S-710)", async () => {
  const one = "1".repeat(64), two = "2".repeat(64), none = "nothing is written";
  // 4.4 seconds of work and a word: eight silent ticks, then one with a word.
  const loop = async (say, most) => {
    const dog = await watchdog();
    let ticks = 0;
    for (; ticks < most && !dog.over().length; ticks += 9) { dog[say](one); dog.ticks(9); }
    assert.deepEqual(dog.listed(), [], none);
    return { ticks, dog };
  };
  const { ticks, dog } = await loop("live", 120);
  assert.deepEqual(dog.over(), [[one]]);
  assert.ok(ticks <= 60, `after ${ticks} ticks`);
  dog.live(two);
  dog.ticks(9);
  assert.deepEqual([dog.over().length, dog.listed()], [1, []], "a card that came after it begins from nothing");
  assert.deepEqual((await loop("out", 120)).dog.over(), [], "in a window out of sight only silence counts");
  const slow = await watchdog();
  for (let i = 0; i < 200; i++) { slow.live(one); slow.ticks(2); }
  assert.deepEqual([slow.over(), slow.listed()], [[], []], "a word every second");
  for (let i = 0; i < 20; i++) { slow.live(); slow.ticks(9); }
  slow.live(one);
  slow.ticks(1);
  assert.deepEqual(slow.over(), [], "what the page did before the card is not the card's");
});

test("after a silence that ended, a new card begins from nothing (S-710)", async () => {
  const [one, two] = ["1", "2"].map((digit) => digit.repeat(64));
  for (const ticks of [11, 29, 500]) {
    const dog = await watchdog();
    dog.live(one);
    dog.ticks(ticks);
    assert.deepEqual([dog.listed(), dog.over()], [[one], [[one]]], `${ticks} ticks: written and told, once`);
    dog.live(two);
    dog.ticks(9);
    assert.deepEqual([dog.listed(), dog.over().length], [[one], 1], `${ticks} ticks`);
  }
});

test("no live card, nothing to write; a long list keeps the latest (S-710)", async () => {
  const sums = Array.from({ length: 1000 }, (_, i) => i.toString(16).padStart(64, "0"));
  const dog = await watchdog({ old: sums.join(" ") });
  dog.live();
  dog.ticks(50);
  assert.equal(dog.disk.writes, 1);
  dog.live("f".repeat(64));
  dog.ticks(11);
  assert.deepEqual(dog.listed(), [...sums.slice(1), "f".repeat(64)]);
  assert.equal(dog.disk.text.length, 65536);
});

test("without its file the watchdog says so, and why (S-710)", async () => {
  for (const refuse of ["folder", "file"])
    assert.deepEqual(JSON.parse(JSON.stringify((await watchdog({ refuse })).said)), [{ why: "its file: TypeError" }]);
});

test("with an empty list the plugin does nothing at all (S-715)", async () => {
  assert.equal(await apply(new Proxy({}, { get: (_, name) => assert.fail(`asked for ${String(name)}`) })), undefined);
});

/** What the plugin gives the app to draw messages with; the watchdog answers at once and `hears` what it is told. */
async function registered({ hears = () => {}, setItem = () => {}, react, relay, then = () => {} } = {}) {
  const { Worker, URL: { createObjectURL } } = globalThis;
  Object.assign(globalThis, { window: new EventTarget(), document: { hidden: false } });
  Object.defineProperty(globalThis, "sessionStorage", { configurable: true, value: { getItem: () => null, setItem } });
  globalThis.Worker = class { postMessage(message) { hears(message); } terminate() {} #told = false; set onmessage(run) { if (this.#told) says = (data) => run({ data }); else setTimeout(run, 0, { data: { gone: [] } }); this.#told = true; } };
  URL.createObjectURL = () => "blob:x";
  let made, stop, says;
  try {
    await (await plugin([BOT])).apply({
      react: react ?? { createElement: (type, props) => ({ type, props }) }, reflect: { get: () => ({ ScriptFrame() {} }) },
      relay: relay ?? { snapshot: () => ({}) },
      conversation: { ui: {}, registerMessage: (one) => void (made = one) }, effect: (run) => void (stop = run()),
    });
    then(made, says);
  } finally {
    Object.assign(globalThis, { Worker });
    URL.createObjectURL = createObjectURL;
    const { revokeObjectURL } = URL;
    URL.revokeObjectURL = () => {};
    stop?.();
    URL.revokeObjectURL = revokeObjectURL;
    for (const name of ["window", "document", "sessionStorage"]) delete globalThis[name];
  }
  return made;
}

test("the app's full storage does not silence the page for the watchdog (S-710)", async () => {
  const heard = [];
  await registered({ hears: (message) => heard.push(message), setItem() { throw new Error("full"); }, then: () => window.dispatchEvent(new Event("visibilitychange")) });
  assert.deepEqual(heard, [{ live: [], hidden: false }]);
});

test("a card the watchdog names is a picture from then on, though its row is off the page (S-710)", async () => {
  const [one, two] = ["1", "2"].map((name) => message(payload(name)));
  await registered({ then: ({ matches }, says) => {
    assert.deepEqual([matches(one), matches(two)], [true, true]);
    says({ over: [payload("1").sha256] });
    assert.deepEqual([matches(one), matches(two)], [false, true]);
  } });
});

test("other HTML in the same message is another card, another text is not", async () => {
  const { component } = await registered();
  const drawn = (html, content) => component({ message: message(payload(html), { content }) });
  const [january, february, marked] = [drawn("<p>January</p>", "January"), drawn("<p>February</p>", "February"), drawn("<p>January</p>", "✔ January")];
  assert.notEqual(january.props.key, february.props.key);
  assert.deepEqual([marked.type, marked.props.key], [january.type, january.props.key]);
});

test("only the card's own picture is left out beside it", async () => {
  const { ownsAttachment } = await registered();
  const own = payload().picture, other = "d".repeat(64), one = message();
  const owns = (url, kind = "image") => ownsAttachment(one, { kind, url });
  assert.equal(owns(`https://media.example/media/${own}.png`), true);
  assert.equal(owns(`https://media.example/media/${own}`), true);
  for (const url of [`${other}.png`, `${other}.png?of=${own}`, `${other}.png#${own}`, `${own}/${other}.png`, `${own}${other}.png`])
    assert.equal(owns(`https://media.example/media/${url}`), false, url);
  assert.equal(owns(`https://media.example/media/${own}.png`, "video"), false);
});

test("a time the app has drawn above the text is not in it again", () => {
  const { content, messageData, authorId } = textOf(message(undefined, { content: "[01:23] The outcome" }));
  assert.deepEqual([content, messageData, authorId], ["The outcome", undefined, BOT]);
  assert.equal(textOf(message(undefined, { content: "The outcome" })).content, "The outcome");
});

/** Render a Card with a minimal hook runner, resizing its row to each width in turn. */
async function sized(widths, heights = { 360: 400, 720: 300 }) {
  const { ResizeObserver: RealResize, IntersectionObserver: RealInter } = globalThis;
  let onResize;
  const cleanups = [];
  globalThis.ResizeObserver = class { constructor(run) { onResize = run; } observe() {} disconnect() {} };
  globalThis.IntersectionObserver = class { observe() {} disconnect() {} };
  const slots = [], effects = [];
  let at = 0;
  const react = {
    createElement: (type, props, ...children) => ({ type, props, children }),
    useRef: (value) => (slots[at] ??= { current: value }, slots[at++]),
    useState: (value) => {
      const i = at++;
      if (!(i in slots)) slots[i] = value;
      return [slots[i], (next) => { slots[i] = typeof next === "function" ? next(slots[i]) : next; }];
    },
    useMemo: (run) => run(),
    useEffect: (run, deps) => {
      const i = at++;
      const prev = slots[i];
      if (!prev || !deps || deps.some((one, n) => !Object.is(one, prev[n]))) {
        slots[i] = deps;
        effects.push(run);
      }
    },
  };
  const results = [];
  try {
    await registered({
      react,
      then: ({ component }) => {
        const { type: Card, props } = component({ message: message(payload(undefined, { heights }), { content: "Sample" }) });
        const host = { clientWidth: 0, lastElementChild: {} };
        const draw = () => {
          at = 0;
          effects.length = 0;
          const tree = Card(props);
          if (tree.props.ref) tree.props.ref.current = host;
          for (const run of effects) {
            const stop = run();
            if (stop) cleanups.push(stop);
          }
          return tree;
        };
        draw();
        for (const room of widths) {
          host.clientWidth = room;
          onResize();
          const tree = draw();
          const card = tree.children.find((one) => one?.props && "data-nomad-card" in one.props);
          results.push({ room, row: tree.props.style, card: card.props.style });
        }
      },
    });
  } finally {
    for (const stop of cleanups) stop();
    Object.assign(globalThis, { ResizeObserver: RealResize, IntersectionObserver: RealInter });
  }
  return results;
}

const px = (value) => {
  if (value === undefined || value === 0 || value === "0") return 0;
  const match = /^(-?\d+(?:\.\d+)?)px$/.exec(String(value).trim());
  assert.ok(match, `expected a pixel length, got ${JSON.stringify(value)}`);
  return Number(match[1]);
};

const sideMargins = (style) => {
  const parts = style.margin ? String(style.margin).trim().split(/\s+/) : [];
  const baseRight = parts.length === 1 ? parts[0] : parts.length >= 2 ? parts[1] : 0;
  const baseLeft = parts.length === 4 ? parts[3] : baseRight;
  return [px(style.marginLeft ?? baseLeft), px(style.marginRight ?? baseRight)];
};

test("a card takes 720 in 720 of room, 360 in 719, and the room itself below 360 without sideways overflow (JOY-11061)", async () => {
  const cases = [
    [720, 720, 300],
    [900, 720, 300],
    [719, 360, 400],
    [360, 360, 400],
    [359, 359, 400],
    [240, 240, 400],
    [0, 0, 400],
  ];
  const drawn = await sized(cases.map(([room]) => room), { 360: 400, 720: 300 });
  for (let i = 0; i < cases.length; i++) {
    const [room, wantWidth, wantHeight] = cases[i];
    const { row, card } = drawn[i];
    assert.equal(row.maxWidth, "100%", `room ${room}: row stays inside the feed`);
    assert.equal(card.width, wantWidth, `room ${room}: width`);
    assert.equal(card.height, wantHeight, `room ${room}: height from data.heights`);
    for (const name of ["border", "borderLeft", "borderRight", "borderWidth"])
      assert.equal(card[name], undefined, `room ${room}: no ${name}`);
    const [left, right] = sideMargins(card);
    assert.deepEqual([left, right], [0, 0], `room ${room}: side margins take no room`);
    const outline = /^(\d+(?:\.\d+)?)px solid /.exec(card.outline ?? "");
    assert.ok(outline, `room ${room}: solid outline (${card.outline})`);
    const outward = Math.max(0, Number(outline[1]) + px(card.outlineOffset ?? 0));
    assert.equal(outward, 0, `room ${room}: outline is drawn inside the card edge`);
    assert.ok(card.width + left + right + outward * 2 <= room, `room ${room}: fits without sideways scroll`);
  }
});
