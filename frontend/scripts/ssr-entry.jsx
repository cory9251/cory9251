// SSR entry for build-time pre-rendering of the public marketing homepage only.
import React from "react";
import { renderToString } from "react-dom/server";
import { StaticRouter } from "react-router";
import CustomersPage from "@/pages/Customers";

export function render(path) {
  return renderToString(
    <StaticRouter location={path}>
      <CustomersPage />
    </StaticRouter>
  );
}
