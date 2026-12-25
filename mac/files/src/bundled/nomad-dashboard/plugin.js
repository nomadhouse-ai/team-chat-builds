// The NomadHouse dashboard as a Buzz page (JOY-8730).
// Buzz loads this one file as it is: no build step and no imports.
// The plugin looks at the view's address only. It reads nothing from the page,
// touches no cookies and sends nothing anywhere.

export const inject = ["react", "pages", "browser"];

const ORIGIN = "https://admin.nomadhouse.ai";
// Cloudflare Access sends a signed-out visitor to the team's own subdomain first.
const isSignIn = (host) =>
  host === "accounts.google.com" || host.endsWith(".cloudflareaccess.com");
const SECTION_KEY = "nomadhouse.dashboard.section";

export const SECTIONS = [
  { id: "home", title: "Главная", path: "/" },
  { id: "analytics", title: "Аналитика", path: "/analytics/#hemily/daily" },
  { id: "marketing", title: "Маркетинг", path: "/marketing/" },
  { id: "kb", title: "База знаний", path: "/kb/" },
];

export function sectionById(id) {
  return SECTIONS.find((section) => section.id === id) ?? SECTIONS[0];
}

/** `visit` above 0 makes an address the view has not opened, so it loads again:
 * the view takes only an address and keeps the page it last showed for it. */
export function sectionUrl(section, visit = 0) {
  const url = new URL(section.path, ORIGIN);
  if (visit > 0) url.searchParams.set("buzz", String(visit));
  return url.href;
}

function parse(address) {
  try {
    return new URL(address);
  } catch {
    return undefined;
  }
}

/** How many of the view's address reports (one each 300 ms) the home page has
 * to hold after a sign-in, so that the load which ends it is not cut off. */
export const SETTLED_REPORTS = 5;

/** The dashboard sends a signed-out visitor to its home page and leaves them
 * there after signing in. `see` answers true once, when the view has been on a
 * sign-in site and then stayed on the home page: open the wanted section again. */
export function createSignInWatcher() {
  let signingIn = false;
  let atHome = 0;
  const reset = () => {
    signingIn = false;
    atHome = 0;
  };
  return {
    reset,
    see(address) {
      const url = parse(address);
      if (url && isSignIn(url.hostname)) {
        signingIn = true;
        atHome = 0;
        return false;
      }
      if (!signingIn || url?.origin !== ORIGIN || url.pathname.startsWith("/cdn-cgi/")) {
        atHome = 0;
        return false;
      }
      if (url.pathname !== "/" && url.pathname !== "/app") {
        reset();
        return false;
      }
      atHome += 1;
      if (atHome < SETTLED_REPORTS) return false;
      reset();
      return true;
    },
  };
}

function rememberedSection() {
  try {
    return sectionById(localStorage.getItem(SECTION_KEY));
  } catch {
    return SECTIONS[0];
  }
}

function remember(section) {
  try {
    localStorage.setItem(SECTION_KEY, section.id);
  } catch {
    // Not remembered this time; the page still works.
  }
}

export function apply(ctx) {
  const React = ctx.react;
  const h = React.createElement;
  // Cordis wraps service functions on each access; React needs one component.
  const View = ctx.browser.View;
  const watcher = createSignInWatcher();
  // Outlives the page, as Buzz's hidden views do.
  let visit = 0;
  let reopen = () => {};

  // One function for the plugin's life: a new one would make Buzz attach the
  // view again on every render. Buzz calls it with the view's current address
  // and asks whether to come back to it.
  const canResumeUrl = (address) => {
    if (watcher.see(address)) {
      reopen();
      return false;
    }
    const url = parse(address);
    return url?.origin === ORIGIN && !url.pathname.startsWith("/cdn-cgi/");
  };

  function Dashboard() {
    const [section, setSection] = React.useState(rememberedSection);
    const [, render] = React.useState(visit);

    React.useEffect(() => {
      reopen = () => {
        visit += 1;
        render(visit);
      };
      return () => {
        reopen = () => {};
      };
    }, []);

    function open(next) {
      watcher.reset();
      // A click on the open section loads it afresh.
      if (next.id === section.id) return reopen();
      remember(next);
      setSection(next);
    }

    return h(
      "section",
      {
        "aria-label": "Дашборд NomadHouse",
        style: {
          display: "flex",
          flexDirection: "column",
          height: "100%",
          minHeight: 0,
          background: "var(--surface-panel)",
        },
      },
      h(
        "nav",
        {
          "aria-label": "Разделы дашборда",
          style: {
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            gap: "var(--space-2)",
            padding: "var(--space-2)",
            borderBottom: "1px solid var(--border-standard)",
          },
        },
        SECTIONS.map((item) =>
          h(
            "button",
            {
              key: item.id,
              type: "button",
              "aria-current": item.id === section.id ? "page" : undefined,
              onClick: () => open(item),
              style:
                item.id === section.id
                  ? { fontWeight: 600, background: "var(--surface-inset)" }
                  : undefined,
            },
            item.title,
          ),
        ),
        // Buzz opens a new-window link in the Mac's own browser.
        h(
          "a",
          {
            href: sectionUrl(section),
            target: "_blank",
            rel: "noopener noreferrer",
            style: { marginInlineStart: "auto" },
          },
          "Открыть в браузере",
        ),
      ),
      ctx.browser.available
        ? h(View, {
            url: sectionUrl(section, visit),
            // Keeps the sign-in between restarts, apart from Buzz's own data (macOS 14+).
            storage: "nomad-dashboard",
            label: "Дашборд",
            canResumeUrl,
          })
        : h(
            "p",
            { role: "status", style: { padding: "var(--space-panel-inset)" } },
            "Показать дашборд внутри Buzz можно только в приложении для Mac. Нажмите «Открыть в браузере».",
          ),
    );
  }

  ctx.pages.register({
    id: "dashboard",
    title: "Дашборд",
    primary: true,
    layout: "workspace",
    component: Dashboard,
  });
}
