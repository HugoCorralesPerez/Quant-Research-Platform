import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../lib/api";
import { bytes, moment } from "../lib/format";
import type { ExperimentSummary, Report } from "../lib/types";
import { Button, Check, TextField } from "../ui/controls";
import { DataTable } from "../ui/DataTable";
import { Dialog, Empty, ErrorBox } from "../ui/feedback";
import { Panel } from "../ui/panels";

const FORMATS = [
  { id: "html", label: "Interactive page", file: "HTML" },
  { id: "pdf", label: "Document to print", file: "PDF" },
  { id: "xlsx", label: "Workbook with the numbers", file: "Excel" },
  { id: "json", label: "Everything, for other programs", file: "JSON" },
];

export function CreateReport({
  experiments,
  onClose,
}: {
  experiments: ExperimentSummary[];
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const [title, setTitle] = useState(experiments.length === 1 ? experiments[0]!.name : "");
  const [formats, setFormats] = useState(FORMATS.map((f) => f.id));
  const investigations = new Set(experiments.map((e) => e.investigation_id));
  const create = useMutation({
    mutationFn: () =>
      api.post<Report>("/reports", {
        title,
        experiment_ids: experiments.map((e) => e.id),
        investigation_id: investigations.size === 1 ? [...investigations][0] : null,
        formats,
      }),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["reports"] });
      onClose();
      void navigate("/reports");
    },
  });
  return (
    <Dialog
      title="Create report"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!title.trim() || !formats.length || create.isPending}
            onClick={() => create.mutate()}
          >
            {create.isPending ? "Creating" : "Create report"}
          </Button>
        </>
      }
    >
      <div className="form">
        <TextField name="Title" value={title} onChange={setTitle} />
        <ul className="muted">
          {experiments.map((e) => (
            <li key={e.id}>
              #{e.id} {e.name}
            </li>
          ))}
        </ul>
        {FORMATS.map((f) => (
          <Check
            key={f.id}
            checked={formats.includes(f.id)}
            onChange={(on) => setFormats(on ? [...formats, f.id] : formats.filter((x) => x !== f.id))}
          >
            {f.label} <span className="muted">{f.file}</span>
          </Check>
        ))}
        <ErrorBox error={create.error} />
      </div>
    </Dialog>
  );
}

export default function Reports() {
  const client = useQueryClient();
  const {
    data = [],
    error,
    isSuccess,
  } = useQuery({ queryKey: ["reports"], queryFn: () => api.get<Report[]>("/reports") });
  const [removing, setRemoving] = useState<Report | null>(null);
  const remove = useMutation({
    mutationFn: (id: number) => api.delete(`/reports/${id}`),
    onSuccess: async () => {
      setRemoving(null);
      await client.invalidateQueries();
    },
  });
  return (
    <>
      <div className="page-head">
        <h1>Reports</h1>
      </div>
      <ErrorBox error={error} />
      {isSuccess && !data.length ? (
        <Empty title="No reports yet">
          <p>Create one from any saved experiment, or run a complete study, which writes its own.</p>
          <Link className="btn primary" to="/experiments">
            Go to Experiments
          </Link>
        </Empty>
      ) : (
        <Panel flush>
          <DataTable
            rows={data}
            rowKey={(r) => r.id}
            columns={[
              {
                id: "t",
                label: "Title",
                value: (r) => r.title,
                render: (r) => <strong style={{ fontWeight: 600 }}>{r.title}</strong>,
              },
              {
                id: "e",
                label: "Experiments",
                render: (r) =>
                  r.experiment_ids.map((id) => (
                    <Link key={id} to={`/experiments/${id}`} style={{ marginRight: 8 }}>
                      #{id}
                    </Link>
                  )),
              },
              { id: "c", label: "Created", value: (r) => r.created_at, render: (r) => moment(r.created_at) },
              {
                id: "f",
                label: "Files",
                render: (r) => (
                  <span className="row">
                    {FORMATS.filter((f) => f.id in r.files).map((f) => (
                      <a
                        key={f.id}
                        href={`/api/reports/${r.id}/${f.id}`}
                        {...(f.id === "html" || f.id === "pdf"
                          ? { target: "_blank", rel: "noreferrer" }
                          : { download: true })}
                      >
                        {f.file} <span className="muted">{bytes(r.files[f.id]!)}</span>{" "}
                        {f.id === "html" ? <ExternalLink size={11} aria-hidden /> : null}
                      </a>
                    ))}
                  </span>
                ),
              },
              {
                id: "d",
                label: "",
                render: (r) => (
                  <Button variant="quiet" style={{ height: 22 }} onClick={() => setRemoving(r)}>
                    Delete
                  </Button>
                ),
              },
            ]}
          />
        </Panel>
      )}
      {removing ? (
        <Dialog
          title="Delete this report?"
          onClose={() => setRemoving(null)}
          footer={
            <>
              <Button onClick={() => setRemoving(null)}>Keep it</Button>
              <Button variant="danger" disabled={remove.isPending} onClick={() => remove.mutate(removing.id)}>
                Delete report
              </Button>
            </>
          }
        >
          <p>The files of “{removing.title}” are removed from this computer. Its experiments are kept.</p>
          <ErrorBox error={remove.error} />
        </Dialog>
      ) : null}
    </>
  );
}
