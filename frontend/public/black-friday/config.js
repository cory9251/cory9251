/* =====================================================================
   BLACK FRIDAY CONFIG — edit these values, nothing else needs to change.
   Shared by /black-friday, /black-friday/thank-you and /thank-you-deposit.
   ===================================================================== */
window.BF_CONFIG = {
  SPOTS_LEFT: 5,
  DEADLINE: "2026-11-30T23:59:00-05:00",
  CALENDLY_URL: "[PASTE CALENDLY LINK]",
  DEPOSIT_URL: "https://square.link/u/Awte9Leg",
  PHONE: "(410) 870-9347",
  GTM_ID: "[PASTE GTM ID]",
  META_PIXEL_ID: "[PASTE PIXEL ID]",

  // Optional media — leave "" and the slot stays hidden until you add it.
  HERO_IMAGE: "",          // real WebP photo of Cory at work, under 150KB, e.g. "/black-friday/img/cory.webp"
  FOUNDER_VIDEO: "",       // 45-second video file or URL (plays on tap only)
  FOUNDER_VIDEO_POSTER: "",
  FOUNDER_PHOTO: "",       // your photo for the founder section, e.g. "/black-friday/img/cory.webp"
  RESULTS_SCREENSHOT: "",  // results screenshot (Google / Google Ads), e.g. "/black-friday/img/results.webp"
  THANKYOU_VIDEO: "",      // 60-second video from Cory on the thank-you pages
  THANKYOU_VIDEO_POSTER: "",
  // 3 review cards — fill in name, date and text from real Google reviews. Empty cards stay hidden.
  REVIEWS: [
    { name: "", date: "", text: "" },
    { name: "", date: "", text: "" },
    { name: "", date: "", text: "" }
  ]
};

/* Tracking bootstrap (GTM + Meta Pixel) — only loads when a real ID is filled in. */
(function () {
  var C = window.BF_CONFIG;
  window.dataLayer = window.dataLayer || [];
  window.bfIsSet = function (v) { return !!v && String(v).indexOf("[PASTE") === -1; };
  if (window.bfIsSet(C.GTM_ID) && /^GTM-[A-Z0-9]+$/.test(C.GTM_ID)) {
    window.dataLayer.push({ "gtm.start": new Date().getTime(), event: "gtm.js" });
    var g = document.createElement("script"); g.async = true; g.src = "https://www.googletagmanager.com/gtm.js?id=" + C.GTM_ID;
    document.head.appendChild(g);
  }
  if (window.bfIsSet(C.META_PIXEL_ID) && /^\d{6,20}$/.test(C.META_PIXEL_ID)) {
    !function (f, b, e, v, n, t, s) { if (f.fbq) return; n = f.fbq = function () { n.callMethod ? n.callMethod.apply(n, arguments) : n.queue.push(arguments); };
      if (!f._fbq) f._fbq = n; n.push = n; n.loaded = !0; n.version = "2.0"; n.queue = []; t = b.createElement(e); t.async = !0; t.src = v;
      s = b.getElementsByTagName(e)[0]; s.parentNode.insertBefore(t, s); }(window, document, "script", "https://connect.facebook.net/en_US/fbevents.js");
    window.fbq("init", C.META_PIXEL_ID);
    window.fbq("track", "PageView");
  }
  window.bfPush = function (event, data) { var o = { event: event }; for (var k in (data || {})) o[k] = data[k]; window.dataLayer.push(o); };
  window.bfPixel = function (name, data) { try { if (window.fbq) window.fbq("track", name, data || {}); } catch (e) {} };
  window.bfTel = function () { return "tel:+1" + String(C.PHONE).replace(/\D/g, "").slice(-10); };
  window.bfSms = function () { return "sms:+1" + String(C.PHONE).replace(/\D/g, "").slice(-10); };
})();
