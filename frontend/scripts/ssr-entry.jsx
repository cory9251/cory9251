// SSR entry for build-time pre-rendering of the public marketing routes only.
import React from "react";
import { renderToString } from "react-dom/server";
import { StaticRouter } from "react-router";
import CustomersPage from "@/pages/Customers";
import ServiceArea, { SERVICE_AREA_SEO } from "@/pages/ServiceArea";
import PropertyManagers, { PROPERTY_MANAGERS_SEO } from "@/pages/PropertyManagers";
import LandlordTurnover, { LANDLORD_TURNOVER_SEO } from "@/pages/LandlordTurnover";

const PAGES = {
  "/": { Component: CustomersPage, seo: null },
  "/service-area": { Component: ServiceArea, seo: SERVICE_AREA_SEO },
  "/property-managers": { Component: PropertyManagers, seo: PROPERTY_MANAGERS_SEO },
  "/landlord-turnover": { Component: LandlordTurnover, seo: LANDLORD_TURNOVER_SEO },
};

export function render(path) {
  const page = PAGES[path];
  if (!page) throw new Error(`no SSR page for ${path}`);
  return renderToString(
    <StaticRouter location={path}>
      <page.Component />
    </StaticRouter>
  );
}

// Per-route <head> overrides (title/description/canonical/og/JSON-LD); null = keep index.html defaults.
export function seo(path) {
  return PAGES[path] ? PAGES[path].seo : null;
}
