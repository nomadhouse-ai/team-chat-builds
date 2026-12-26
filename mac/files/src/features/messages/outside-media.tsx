// NomadHub: a message's picture or video from elsewhere is not loaded. Its address is shown, and opening it
// is the reader's own click.

// The hosts pictures may load from: the img-src of our content policy.
const PICTURE_HOSTS = new Set([
  "dwwgwmfqqjotj.cloudfront.net",
  "d2z0pbxrxbsiz5.cloudfront.net",
  "avatars.githubusercontent.com",
  "user-images.githubusercontent.com",
  "private-user-images.githubusercontent.com",
  "raw.githubusercontent.com",
]);

/** Whether loading `url` would reach a host the message's author chose. `source` is what the media proxy
 * made of it: the relay's own media gets an address of the app's, anything else stays as it is. */
export function isElsewhere(url: string, source: string | undefined): boolean {
  if (source !== url) return false;
  try {
    const { protocol, host } = new URL(url);
    return protocol !== "https:" || !PICTURE_HOSTS.has(host);
  } catch {
    return true;
  }
}

/** The address as it is; a long one is cut in the middle, with its host kept whole. */
export function shownAddress(url: string): string {
  const head = Math.max(url.indexOf("/", "https://".length) + 1, 48);
  return url.length <= head + 32
    ? url
    : `${url.slice(0, head)}…${url.slice(-24)}`;
}

export function OutsideMedia({ urls }: { urls: readonly string[] }) {
  return urls.map((url) => (
    <a
      key={url}
      href={url}
      target="_blank"
      rel="noreferrer"
      style={{
        display: "block",
        overflowWrap: "anywhere",
        textDecoration: "underline",
      }}
    >
      {shownAddress(url)}
    </a>
  ));
}
