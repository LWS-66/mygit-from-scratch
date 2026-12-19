import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type AnchorHTMLAttributes,
  type MouseEvent,
  type ReactNode,
} from "react";
import { navigate, parseLocation, type ParsedLocation } from "../lib/router";

interface RouterValue {
  location: ParsedLocation;
  /** Programmatic navigation (pushState by default). */
  navigate: (to: string, options?: { replace?: boolean }) => void;
}

const RouterContext = createContext<RouterValue | null>(null);

function readLocation(): ParsedLocation {
  const { pathname, search, hash } = window.location;
  return parseLocation(pathname, search, hash);
}

export function RouterProvider({ children }: { children: ReactNode }) {
  const [location, setLocation] = useState<ParsedLocation>(() => readLocation());

  useEffect(() => {
    const onPopState = () => setLocation(readLocation());
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  // Keep the document title in sync with the route (deep links work on refresh
  // because the server falls back to index.html for extension-less paths).
  useEffect(() => {
    const route = location.route;
    let title = "mygit";
    if (route.name === "graph") title = "mygit · 提交图";
    else if (route.name === "commit") title = `mygit · 提交 ${route.hash.slice(0, 7)}`;
    else if (route.name === "tree") title = `mygit · 文件树 ${route.rev.slice(0, 12)}`;
    else title = "mygit · 页面不存在";
    document.title = title;
  }, [location]);

  const value = useMemo<RouterValue>(
    () => ({ location, navigate: (to, options) => navigate(to, options) }),
    [location],
  );

  return <RouterContext.Provider value={value}>{children}</RouterContext.Provider>;
}

export function useRouter(): RouterValue {
  const value = useContext(RouterContext);
  if (!value) throw new Error("useRouter must be used inside <RouterProvider>");
  return value;
}

export interface LinkProps extends Omit<AnchorHTMLAttributes<HTMLAnchorElement>, "href"> {
  to: string;
  children: ReactNode;
}

/**
 * Anchor that performs client-side navigation for plain left clicks while
 * keeping real hrefs so middle-click / ctrl-click / copy-link still work.
 */
export function Link({ to, children, onClick, ...rest }: LinkProps) {
  const { navigate: go } = useRouter();
  const handleClick = (event: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(event);
    if (event.defaultPrevented) return;
    if (event.button !== 0) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    // `target="_blank"` etc. should keep native behaviour.
    if (rest.target && rest.target !== "_self") return;
    event.preventDefault();
    go(to);
  };
  return (
    <a href={to} onClick={handleClick} {...rest}>
      {children}
    </a>
  );
}

/** Calls `callback` whenever the `popstate` event fires (back/forward). */
export function usePopState(callback: () => void): void {
  const callbackRef = useRef(callback);
  callbackRef.current = callback;
  const stable = useCallback(() => callbackRef.current(), []);
  useEffect(() => {
    window.addEventListener("popstate", stable);
    return () => window.removeEventListener("popstate", stable);
  }, [stable]);
}
