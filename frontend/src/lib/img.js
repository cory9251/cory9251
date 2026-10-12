// Unsplash delivers the original (~3–5 MB) unless a width is requested.
// Build a responsive src/srcSet so phones download a phone-sized file.
const WIDTHS = [480, 768, 1200, 1600];

export const unsplashSrc = (url, w) =>
  `${url}&w=${w}&auto=format&fit=crop`;

export const unsplashSet = (url) => ({
  src: unsplashSrc(url, 1200),
  srcSet: WIDTHS.map((w) => `${unsplashSrc(url, w)} ${w}w`).join(", "),
});
