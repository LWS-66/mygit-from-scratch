import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { RouterProvider } from "./router/context";
import "./styles.css";

const container = document.getElementById("root");
if (!container) {
  throw new Error("mygit: #root container not found in index.html");
}

createRoot(container).render(
  <StrictMode>
    <RouterProvider>
      <App />
    </RouterProvider>
  </StrictMode>,
);
