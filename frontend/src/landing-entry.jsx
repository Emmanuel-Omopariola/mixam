import React from "react";
import { createRoot } from "react-dom/client";

const container = document.getElementById("landing-root");

if (container && window.location.pathname === "/") {
  Promise.all([
    import("./LandingPage.jsx"),
    import("./landing.css"),
  ]).then(([{ default: LandingPage }]) => {
    if (window.location.pathname === "/") {
      createRoot(container).render(<LandingPage />);
    }
  });
}
