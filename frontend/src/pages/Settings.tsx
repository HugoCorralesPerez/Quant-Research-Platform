import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../lib/api";
import { bytes, words } from "../lib/format";
import { defaults, draft, factoryDefaults, newConfig } from "../lib/store";
import type { Source, SystemInfo } from "../lib/types";
import { Button, NumberField } from "../ui/controls";
import { DataTable } from "../ui/DataTable";
import { Callout, ErrorBox, Facts } from "../ui/feedback";
import { Panel, resetLayouts } from "../ui/panels";

const LIBRARIES: Record<string, string> = {
  numpy: "NumPy",
  pandas: "pandas",
  scipy: "SciPy",
  scikit_learn: "scikit-learn",
  "scikit-learn": "scikit-learn",
  statsmodels: "statsmodels",
};
const ISOLATION: Record<string, string> = {
  ast_allow_list: "Only allowed language features",
  separate_process: "Separate process",
  cpu_and_time_limits: "Limits on time and memory",
  network_blocked_by_os: "Network blocked by the system",
  file_writes_blocked_by_os: "File writing blocked by the system",
};

export default function Settings() {
  const [values, setValues] = defaults.use();
  const [message, setMessage] = useState("");
  const { data: s, error } = useQuery({
    queryKey: ["system"],
    queryFn: () => api.get<SystemInfo>("/system"),
  });
  const { data: sources = [] } = useQuery({
    queryKey: ["sources"],
    queryFn: () => api.get<Source[]>("/sources"),
  });
  const set = (key: keyof typeof values) => (v: number | null) => setValues({ ...values, [key]: v ?? 0 });
  return (
    <>
      <div className="page-head">
        <h1>Settings</h1>
      </div>
      <div className="stack">
        <ErrorBox error={error} />
        {message ? <Callout tone="ok">{message}</Callout> : null}
        <div className="cols">
          <Panel title="Starting values">
            <div className="form">
              <p className="muted">Used when you start new settings. Kept in this browser.</p>
              <div className="pair">
                <NumberField
                  name="Initial capital"
                  min={1}
                  value={values.initial_capital}
                  onChange={(v) => v !== null && set("initial_capital")(v)}
                />
                <NumberField
                  name="Risk-free rate"
                  unit="%"
                  scale={100}
                  value={values.risk_free_rate}
                  onChange={set("risk_free_rate")}
                />
                <NumberField
                  name="Commission"
                  unit="bps"
                  min={0}
                  value={values.commission_bps}
                  onChange={set("commission_bps")}
                />
                <NumberField
                  name="Slippage"
                  unit="bps"
                  min={0}
                  value={values.slippage_bps}
                  onChange={set("slippage_bps")}
                />
              </div>
              <div className="row">
                <Button
                  onClick={() => {
                    draft.set((c) => newConfig(c.datasets));
                    setMessage("New settings started in the Strategy Lab and Backtesting.");
                  }}
                >
                  Start new settings with these values
                </Button>
                <Button variant="quiet" onClick={() => setValues(factoryDefaults)}>
                  Restore original values
                </Button>
                <Button
                  variant="quiet"
                  onClick={() => {
                    resetLayouts();
                    setMessage("Every page has its original panel arrangement.");
                  }}
                >
                  Reset panel arrangement
                </Button>
              </div>
            </div>
          </Panel>
          {s ? (
            <Panel title="This installation">
              <Facts
                items={[
                  ["Data folder", <code key="d">{s.data_dir}</code>],
                  ["Prices", bytes(s.store_bytes)],
                  ["Database", bytes(s.database_bytes)],
                  ["Largest upload", `${s.max_upload_mb} MB`],
                  ["Code time limit", `${s.sandbox_timeout_s} seconds`],
                  ["Downloads", s.network_enabled ? "Allowed" : "Turned off"],
                  [
                    "Code",
                    `${s.code.package}, ${s.code.commit?.slice(0, 10) ?? "no commit"}${s.code.dirty ? ", with uncommitted changes" : ""}`,
                  ],
                  ...Object.entries(s.environment).map(([k, v]): [string, string] => [
                    LIBRARIES[k] ?? words(k),
                    v,
                  ]),
                ]}
              />
              <p className="note">
                To change these values set <code>QRP_</code> variables in the <code>.env</code> file and
                restart the server.
              </p>
            </Panel>
          ) : null}
          {s ? (
            <Panel title="Isolation of your Python code">
              <Facts
                items={Object.entries(s.isolation).map(([k, v]) => [
                  ISOLATION[k] ?? words(k),
                  v ? "Active" : "Not available on this system",
                ])}
              />
              <p className="note">
                Isolation reduces the damage that a mistake can do. It is not a guarantee against hostile
                code.
              </p>
            </Panel>
          ) : null}
          <Panel title="Data sources" flush>
            <DataTable
              rows={sources}
              rowKey={(x) => x.id}
              columns={[
                {
                  id: "n",
                  label: "Source",
                  render: (x) =>
                    x.url ? (
                      <a href={x.url} target="_blank" rel="noreferrer">
                        {x.name}
                      </a>
                    ) : (
                      x.name
                    ),
                },
                { id: "l", label: "Terms", render: (x) => x.license },
                { id: "r", label: "Redistributable", render: (x) => (x.redistributable ? "Yes" : "No") },
              ]}
            />
          </Panel>
        </div>
      </div>
    </>
  );
}
