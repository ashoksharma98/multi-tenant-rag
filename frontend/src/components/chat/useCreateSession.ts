import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { chatApi } from "@/api/chat";
import { useToast } from "@/components/ui/Toast";

/** Creates a chat session, refreshes the session list, and opens the new session. */
export function useCreateSession() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();

  return useMutation({
    mutationFn: () => chatApi.createSession(),
    onSuccess: (session) => {
      void queryClient.invalidateQueries({ queryKey: ["chat", "sessions"] });
      navigate(`/chat/${session.id}`);
    },
    onError: (err) => toast.error(err.message),
  });
}
