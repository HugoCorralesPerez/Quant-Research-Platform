import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { api } from "../lib/api";
import type { RunOutput } from "../lib/store";
import type { Experiment, InvestigationSummary } from "../lib/types";
import { Button, Field, SelectField, TextField } from "./controls";
import { Dialog, ErrorBox } from "./feedback";

export const splitTags = (text: string) => [
  ...new Set(
    text
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean),
  ),
];

export function SaveExperiment({
  output,
  suggestion,
  onClose,
}: {
  output: RunOutput;
  suggestion: string;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const [name, setName] = useState(suggestion);
  const [hypothesis, setHypothesis] = useState("");
  const [notes, setNotes] = useState("");
  const [tags, setTags] = useState("");
  const [investigation, setInvestigation] = useState("");
  const { data: investigations = [] } = useQuery({
    queryKey: ["investigations"],
    queryFn: () => api.get<InvestigationSummary[]>("/investigations"),
  });
  const save = useMutation({
    mutationFn: () =>
      api.post<Experiment>("/experiments", {
        kind: output.kind,
        config: output.config,
        name,
        hypothesis,
        notes,
        tags: splitTags(tags),
        investigation_id: investigation ? Number(investigation) : null,
      }),
    onSuccess: async (e) => {
      await client.invalidateQueries();
      void navigate(`/experiments/${e.id}`);
    },
  });
  return (
    <Dialog
      title="Save as experiment"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!name.trim() || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? "Saving" : "Save experiment"}
          </Button>
        </>
      }
    >
      <div className="form">
        <TextField name="Name" value={name} onChange={setName} />
        <Field name="Hypothesis" hint="What you expected, written before looking further into the results.">
          <textarea
            className="input"
            rows={3}
            value={hypothesis}
            onChange={(e) => setHypothesis(e.target.value)}
          />
        </Field>
        <Field name="Notes">
          <textarea className="input" rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <div className="pair">
          <TextField name="Tags" value={tags} onChange={setTags} placeholder="trend, fx" />
          <SelectField
            name="Investigation"
            value={investigation}
            onChange={setInvestigation}
            options={[
              { value: "", label: "None" },
              ...investigations.map((i) => ({ value: String(i.id), label: i.title })),
            ]}
          />
        </div>
        <p className="muted">
          The server runs the settings again and records the result with the data hash, code version and seed.
        </p>
        <ErrorBox error={save.error} />
      </div>
    </Dialog>
  );
}
