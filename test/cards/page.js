// Runs in the app's own page, through the stand's hook plugin. What it keeps between calls is in globalThis.stand.
export default async function ({ ctx, createRoot, send, args: { do: what, ...args } }) {
  return (globalThis.stand ??= make())[what](args);

  function make() {
    const h = ctx.react.createElement;
    const pause = (ms) => new Promise((done) => setTimeout(done, ms));
    const rect = (element) => { const { left, top, width, height } = element.getBoundingClientRect(); return { left, top, width, height }; };
    const scrolls = (element) => ["auto", "scroll"].includes(getComputedStyle(element).overflowY) && element.scrollHeight > element.clientHeight;
    const feed = () => {
      let at = document.querySelector("[data-channel-timeline]");
      if (at && !scrolls(at)) at = [...at.querySelectorAll("*")].find(scrolls) ?? at;
      while (at && !scrolls(at) && at.parentElement) at = at.parentElement;
      return at;
    };
    const rows = (id) => [...document.querySelectorAll(`[data-channel-timeline] [data-message-id="${id}"]`)];
    const row = (id) => rows(id).find((one) => one.querySelector("[data-nomad-card], img")) ?? rows(id)[0];
    const card = (id) => row(id)?.querySelector("[data-nomad-card]");
    const state = (id) => {
      const at = row(id), live = card(id);
      return {
        shown: Boolean(at), phase: live?.dataset.nomadCard ?? null, frame: Boolean(live?.querySelector("iframe")),
        picture: Boolean(at?.querySelector("img[src*='media']")), text: at?.innerText.slice(0, 300) ?? "",
        box: live ? rect(live) : null, outline: live ? getComputedStyle(live).outline : null,
      };
    };

    // A card tells the stand what it reached by a message to the app's window. ScriptFrame lets no listener hear such
    // messages, but it reads them itself: that is where they are seen.
    const get = Object.getOwnPropertyDescriptor(MessageEvent.prototype, "data").get;
    Object.defineProperty(MessageEvent.prototype, "data", { configurable: true, get() {
      const data = get.call(this);
      if (data?.stand) send({ type: "said", ...data });
      return data;
    } });

    // When each card came on the screen and when it lived.
    const times = new Map();
    const see = (holder) => {
      const id = holder.closest("[data-message-id]")?.dataset.messageId;
      if (!id) return;
      if (!times.has(id)) {
        times.set(id, {});
        new IntersectionObserver((list) => {
          if (list.some((one) => one.isIntersecting)) times.get(id).seen ??= performance.now();
        }).observe(holder);
      }
      if (holder.dataset.nomadCard === "lives") times.get(id).lives ??= performance.now();
    };
    new MutationObserver((changes) => {
      for (const { target, addedNodes } of changes) {
        if (target.dataset?.nomadCard) see(target);
        for (const node of addedNodes) if (node.querySelectorAll) for (const one of node.querySelectorAll("[data-nomad-card]")) see(one);
      }
    }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-nomad-card"] });
    let most = 0;
    const count = () => { most = Math.max(most, document.querySelectorAll("[data-nomad-card] iframe").length); };
    setInterval(() => { count(); send({ type: "beat", hidden: document.hidden }); }, 200);

    // A tour comes when it likes and lies over the feed.
    setInterval(() => [...document.querySelectorAll("button")].find((one) => ["Next", "Got it", "Stay messy"].includes(one.textContent.trim()) && one.checkVisibility())?.click(), 500);

    const find = async (id) => {
      // A row far from the screen is not in the page. The feed corrects its place as rows are measured, so walk up from
      // the newest message and give up only when nothing moves for a while.
      const way = [];
      for (let still = 0, list = feed(), first = !row(id); !row(id); await pause(120)) {
        list = feed();
        const was = list.scrollTop;
        list.scrollTop = first ? list.scrollHeight : was - 300;
        first = false;
        still = Math.abs(list.scrollTop - was) < 1 ? still + 1 : 0;
        way.push(Math.round(list.scrollTop));
        if (still > 15 || way.length > 400) throw new Error(`the row is nowhere in the feed: ${way.length} steps ${way.slice(0, 5)} … ${way.slice(-3)} of ${list.scrollHeight}, ${document.querySelectorAll("[data-channel-timeline] [data-message-id]").length} rows`);
      }
    };

    let naked, turned = [];
    return {
      // Into a channel, past the first screens and tours, by the page's own buttons.
      enter: async ({ name, id }) => {
        const pressed = [];
        for (let turn = 0; turn < 60; turn++) {
          const buttons = [...document.querySelectorAll("button, a, [role=button], [role=treeitem], [role=link], [role=option]")].filter((one) => one.checkVisibility());
          const by = (...labels) => buttons.findLast((one) => labels.includes(one.textContent.trim()) || labels.includes(one.getAttribute("aria-label")));
          const timeline = document.querySelector("[data-channel-timeline]");
          const tour = by("Got it", "Stay messy", "Skip", "Skip for now", "Next", "Get started", "Continue", "Done");
          if (tour) { pressed.push(tour.textContent.trim()); tour.click(); }
          else if (timeline?.dataset.channelTimeline === id) return { pressed, turns: turn };
          else { const channel = by(name, `#${name}`); if (channel) { pressed.push(name); channel.click(); } }
          await pause(500);
        }
        return { missing: true, pressed, buttons: [...document.querySelectorAll("button, a")].map((one) => one.textContent.trim()).filter(Boolean).slice(0, 60) };
      },
      nobody: ({ on }) => { if (on) localStorage.setItem("stand-no-bots", "1"); else localStorage.removeItem("stand-no-bots"); return true; },
      // The plugin's code as it is now in the repository, in place of the built one.
      hot: async ({ code }) => {
        const url = URL.createObjectURL(new Blob([code], { type: "text/javascript" }));
        const own = { react: ctx.react, conversation: ctx.conversation, relay: ctx.reflect.get("relay"), reflect: ctx.reflect, effect: (run) => ctx.effect(run) };
        try { await (await import(url)).apply(own); return { started: true }; } catch (error) { return { refused: String(error) }; }
      },
      state: ({ id }) => state(id),
      // Waits for a card to get to a phase; "picture" is the phase of one the app shows without us.
      until: async ({ id, phase, ms = 15000 }) => {
        for (const end = performance.now() + ms; performance.now() < end; await pause(50)) {
          (row(id) ? row(id).scrollIntoView({ block: "center" }) : feed()?.scrollTo(0, 1e9));
          const now = state(id);
          if (phase === "picture" ? now.shown && !now.phase && now.picture : now.phase === phase) return { ...now, came: true };
        }
        return { ...state(id), came: false };
      },
      times: () => Object.fromEntries([...times].map(([id, { seen, lives }]) => [id, seen === undefined || lives === undefined ? null : Math.round(lives - seen)])),
      most: ({ reset }) => { count(); const was = most; if (reset) most = 0; return was; },
      facts: () => ({ address: location.href, history: history.length, marks: document.querySelectorAll("[id^=stand-mark]").length,
        frames: [...document.querySelectorAll("iframe")].length, width: innerWidth, height: innerHeight, title: document.title,
        words: document.documentElement.outerHTML.includes("STANDMARK") }),
      // Geometry, outline and horizontal scroll of a live card in the feed (JOY-11061).
      width: ({ id }) => {
        const live = card(id), iframe = live?.querySelector("iframe"), list = feed();
        if (!live || !iframe || !list) return { missing: true };
        const style = getComputedStyle(live);
        const box = rect(live), frame = rect(iframe), feedBox = rect(list);
        let left = 0, top = 0, right = innerWidth, bottom = innerHeight;
        const overflow = [];
        for (let at = live.parentElement; at; at = at.parentElement) {
          const css = getComputedStyle(at);
          if (css.overflowX !== "visible" || css.overflowY !== "visible") {
            const r = rect(at);
            left = Math.max(left, r.left);
            top = Math.max(top, r.top);
            right = Math.min(right, r.left + r.width);
            bottom = Math.min(bottom, r.top + r.height);
          }
          if (at.scrollWidth > at.clientWidth + 0.5)
            overflow.push({ tag: at.tagName, scrollWidth: at.scrollWidth, clientWidth: at.clientWidth, overflowX: css.overflowX });
          if (at === list) break;
        }
        const before = list.scrollLeft;
        list.scrollLeft = 50;
        const moved = list.scrollLeft;
        list.scrollLeft = before;
        return {
          setting: localStorage.getItem("buzz-message-width.v1"),
          measure: document.documentElement.style.getPropertyValue("--buzz-message-width"),
          room: rect(live.parentElement).width,
          row: { width: live.parentElement.clientWidth, scrollWidth: live.parentElement.scrollWidth },
          box, frame,
          clip: { left, top, right, bottom },
          feed: { ...feedBox, scrollWidth: list.scrollWidth, clientWidth: list.clientWidth, moved },
          overflow,
          outline: style.outline, outlineOffset: style.outlineOffset, outlineColor: style.outlineColor,
          screen: { width: screen.width, height: screen.height, dpr: devicePixelRatio, innerWidth, innerHeight },
        };
      },
      // The sidebar open or away, by the app's own button. One press, for a second would take the first back; then the state
      // itself is waited for: what the app says of it, and the feed standing still at its new width.
      sidebar: async ({ open, ms = 10000 }) => {
        const button = () => document.querySelector("[data-shell-sidebar-toggle]");
        const opened = () => { const at = document.getElementById("shell-navigation"); return at ? at.dataset.sidebarOpen === "true" : null; };
        let pressed = null, still = 0, was;
        for (const end = performance.now() + ms; performance.now() < end; await pause(100)) {
          if (pressed === null && opened() === !open && button()) { pressed = button().getAttribute("aria-label"); button().click(); }
          const now = JSON.stringify(rect(feed()));
          still = opened() === open && now === was ? still + 1 : 0;
          was = now;
          if (still >= 5) break;
        }
        return { came: still >= 5, open: opened(), pressed, button: button()?.getAttribute("aria-label") ?? null, feed: rect(feed()) };
      },
      // The room a card has in its row, once it is `width` or when the time is up.
      room: async ({ id, width, ms = 10000 }) => {
        const room = () => { const at = card(id)?.parentElement; return at ? rect(at).width : null; };
        for (const end = performance.now() + ms; performance.now() < end && Math.round(room()) !== width; await pause(100));
        return room();
      },
      place: ({ id }) => ({ feed: rect(feed()), top: feed().scrollTop, box: state(id).box }),
      find: async ({ id }) => { await find(id); return true; },
      put: async ({ id, part = 0.3 }) => {
        // The feed measures rows as they come in, moves the others by that, and may take ours out of the page again. So it
        // is there only when it has stood in its place for half a second.
        let off;
        for (let still = 0, turn = 0; still < 5; turn++) {
          if (turn > 100) throw new Error(`the row does not come to its place: ${off} px off`);
          await find(id);
          const list = feed(), was = list.scrollTop;
          off = Math.round(rect(card(id) ?? row(id)).top - rect(list).top - list.clientHeight * part);
          list.scrollTop += off;
          // At an end of the feed there is no more way to go.
          still = Math.abs(list.scrollTop - was) < 1 ? still + 1 : 0;
          await pause(100);
        }
        await find(id);
        return { feed: rect(feed()), top: feed().scrollTop, box: rect(card(id) ?? row(id)) };
      },
      shorter: ({ id, by }) => { const at = card(id); at.style.height = `${at.offsetHeight - by}px`; return at.offsetHeight; },
      sweep: async ({ turns }) => {
        const list = feed();
        for (let turn = 0; turn < turns; turn++)
          for (let at = 0; at <= 20; at++) { list.scrollTop = (turn % 2 ? at : 20 - at) / 20 * list.scrollHeight; await pause(60); count(); }
        return { most, height: list.scrollHeight };
      },
      // How far a row stands from the card above it, from the card's start until it has lived for a while.
      watch: ({ above, id }) => {
        const gaps = new Set(), phases = new Set(), end = performance.now() + 9000;
        const look = () => {
          const phase = card(above)?.dataset.nomadCard, at = row(id);
          if (at && phase && phase !== "waits") { phases.add(phase); gaps.add(Math.round(rect(at).top - rect(row(above)).top)); }
          if (performance.now() < end) requestAnimationFrame(look); else send({ type: "watched", gaps: [...gaps], phases: [...phases] });
        };
        look();
        return true;
      },
      // What a row shows from now on, at every change of the page: which of these words, the card's phase, which frame it
      // is in the order of coming.
      turns: ({ id, words }) => {
        const frames = [];
        turned = [];
        const look = () => {
          const at = row(id), live = card(id), frame = live?.querySelector("iframe");
          if (frame && !frames.includes(frame)) frames.push(frame);
          const now = { words: words.findIndex((one) => at?.textContent.includes(one)), phase: live?.dataset.nomadCard ?? null, frame: frame ? frames.indexOf(frame) : null };
          if (JSON.stringify(now) !== JSON.stringify(turned.at(-1))) turned.push(now);
        };
        look();
        new MutationObserver(look).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["data-nomad-card"] });
        return true;
      },
      turned: () => turned,
      // The app's own field for a message.
      composer: () => {
        const at = [...document.querySelectorAll("textarea, [contenteditable=true], [contenteditable='']")].filter((one) => one.checkVisibility() && rect(one).width > 200).at(-1);
        return { box: rect(at), text: at.value ?? at.textContent };
      },
      reload: () => { setTimeout(() => location.reload(), 100); return true; },
      images: ({ id }) => [...row(id).querySelectorAll("img[src*='media']")].map((one) => one.src),
      dark: ({ on }) => { const { classList } = document.documentElement; const was = classList.contains("dark"); classList.toggle("dark", on ?? !was); return { was }; },
      listen: () => { addEventListener("mousemove", (event) => { globalThis.standAt = { x: event.clientX, y: event.clientY }; }, true); return true; },
      pointer: () => globalThis.standAt ?? null,
      busy: ({ ms }) => { setTimeout(() => { for (const end = Date.now() + ms; Date.now() < end;); }, 50); return true; },
      // A Mac with too much to do: the page works by pieces of `part` ms and rests a little between them.
      drag: ({ ms, part }) => {
        const over = Date.now() + ms;
        setTimeout(function again() { for (const end = Date.now() + part; Date.now() < end;); if (Date.now() < over) setTimeout(again, 5); }, 50);
        return true;
      },
      // The storage of the window, to its last letter.
      fill: ({ on }) => {
        for (const key of Object.keys(sessionStorage)) if (key.startsWith("stand-fill")) sessionStorage.removeItem(key);
        if (on) for (let size = 4e6, i = 0; size >= 1;) try { sessionStorage.setItem(`stand-fill${i++}`, "x".repeat(size)); } catch { size = Math.floor(size / 2); }
        return true;
      },
      // The app's window that closes: its field had the focus, the place that gets it back is a card.
      closing: async ({ id }) => {
        const field = document.body.appendChild(document.createElement("input"));
        field.focus();
        await pause(100);
        const had = document.activeElement === field;
        card(id).querySelector("iframe").focus();
        field.remove();
        await pause(500);
        return { had, back: document.activeElement === card(id)?.querySelector("iframe"), ...state(id) };
      },
      // And a real one of the app: its search, opened while a card has the focus.
      search: async ({ id }) => {
        card(id).querySelector("iframe").focus();
        document.querySelector('[aria-label="Search Buzz"]').click();
        for (let turn = 0; turn < 40 && !document.activeElement.matches("input"); turn++) await pause(50);
        return document.activeElement.matches("input");
      },
      focus: ({ id }) => document.activeElement === card(id)?.querySelector("iframe") ? "the card" : document.activeElement.tagName,
      socket: ({ address }) => { new WebSocket(address); return true; },
      // A page of the network in a frame of the app: our policy has no place for one (S-704).
      frame: ({ address }) => new Promise((done) => {
        const frame = document.createElement("iframe");
        const end = (value) => { frame.remove(); done(value); };
        document.addEventListener("securitypolicyviolation", (event) => end({ refused: event.effectiveDirective }), { once: true });
        setTimeout(() => end({ refused: null }), 5000);
        frame.src = address;
        document.body.append(frame);
      }),
      // A ScriptFrame of its own, without the plugin: here the cage can be another one.
      naked: ({ code, height = 200 }) => new Promise((done) => {
        naked?.();
        const holder = document.createElement("div");
        holder.popover = "manual";
        holder.style.cssText = `position:fixed;inset:auto;left:300px;top:100px;width:360px;height:${height}px;margin:0;padding:0;border:0;background:#fff`;
        document.body.append(holder);
        holder.showPopover();
        const root = createRoot(holder);
        naked = () => { naked = undefined; root.unmount(); holder.remove(); };
        const Frame = ctx.reflect.get("ui").ScriptFrame;
        root.render(h(Frame, { title: "Stand", code, interactive: true, onFailure: (reason) => { send({ type: "naked", reason }); done({ failed: reason }); },
          onConnect: (port) => { port.onmessage = ({ data }) => { if (data.type === "ready" || data.type === "error") done({ box: rect(holder), [data.type]: true }); }; } }));
        setTimeout(() => done({ silent: true }), 6000);
      }),
      bare: () => { naked?.(); return true; },
    };
  }
}
