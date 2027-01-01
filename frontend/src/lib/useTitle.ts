import { useEffect } from "react";

/** Names the browser tab after the screen. */
export function useTitle(title: string | undefined) {
  useEffect(() => {
    document.title = title ? `${title} · AI Engine` : "AI Engine";
  }, [title]);
}
