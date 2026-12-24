import { useMutation } from "@tanstack/react-query";
import { api } from "./api";
import { lastRuns, type RunOutput } from "./store";

/** Runs a study on the server and keeps the last result of `slot` while the application is open. */
export function useRunner(slot: string) {
  const [all, setAll] = lastRuns.use();
  const mutation = useMutation({
    mutationFn: async ({ kind, config }: { kind: string; config: object }) => {
      const submitted = JSON.stringify(config);
      const out = await api.post<Omit<RunOutput, "submitted">>(`/runs/${kind}`, { config });
      return { ...out, submitted };
    },
    onSuccess: (out) => setAll((old) => ({ ...old, [slot]: out })),
  });
  return {
    output: all[slot],
    run: (kind: string, config: object) => mutation.mutate({ kind, config }),
    busy: mutation.isPending,
    error: mutation.error,
  };
}
