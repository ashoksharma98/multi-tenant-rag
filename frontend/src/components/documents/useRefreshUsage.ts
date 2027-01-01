import { useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";

/**
 * Documents are charged when the background work is done, not on upload. Reloads
 * the balance and usage when fewer documents are being processed than before.
 */
export function useRefreshUsage(processing: number) {
  const queryClient = useQueryClient();
  const previous = useRef(processing);
  useEffect(() => {
    if (processing < previous.current) {
      void queryClient.invalidateQueries({ queryKey: ["tenant", "credits"] });
      void queryClient.invalidateQueries({ queryKey: ["analytics"] });
    }
    previous.current = processing;
  }, [processing, queryClient]);
}
