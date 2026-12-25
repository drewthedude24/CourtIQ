import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
// The typeface, bundled with the page so nothing is loaded from another site. This one file
// holds every weight and width of Archivo.
import "@fontsource-variable/archivo/wdth.css";
import "./App.css";

// The ! tells TypeScript this element is always there (it is in index.html).
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
