import { render, type RenderOptions, type RenderResult } from "@testing-library/react";
import { App } from "../App";
import { RouterProvider } from "../router/context";

/**
 * Navigates the jsdom history to `path` (e.g. "/commit/abc") before rendering
 * the whole app, so routing behaves like a fresh page load / deep link.
 */
export function goto(path: string): void {
  window.history.replaceState(null, "", path);
}

/** Renders the full mygit app (router + shell + page) at the given URL. */
export function renderApp(path = "/", options?: Omit<RenderOptions, "wrapper">): RenderResult {
  goto(path);
  return render(
    <RouterProvider>
      <App />
    </RouterProvider>,
    options,
  );
}
