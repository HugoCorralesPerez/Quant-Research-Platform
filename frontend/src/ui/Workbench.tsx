import { Play, Save } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ResultView } from "../features/ResultView";
import { useDatasets } from "../lib/api";
import type { useRunner } from "../lib/run";
import { Button } from "./controls";
import { Callout, ErrorBox } from "./feedback";
import { SaveExperiment } from "./SaveExperiment";

/** Settings on the left, result on the right. Every section that runs something uses it. */
export function Workbench({
  title,
  form,
  above,
  runner,
  kind,
  config,
  runLabel,
  blocked,
  saveName,
  empty,
  hideRun,
  datasetIds,
  children,
}: {
  title: string;
  form: ReactNode;
  above?: ReactNode;
  runner: ReturnType<typeof useRunner>;
  kind: string;
  config: object;
  runLabel: string;
  /** Reason why the settings cannot be run yet. */
  blocked?: string;
  saveName: string;
  empty: ReactNode;
  hideRun?: boolean;
  datasetIds: number[];
  children?: ReactNode;
}) {
  const [saving, setSaving] = useState(false);
  const { data: datasets = [] } = useDatasets();
  const output = runner.output?.kind === kind ? runner.output : undefined;
  const resultRef = useRef<HTMLDivElement>(null);
  const result = output?.result;
  useEffect(() => {
    // On a narrow screen the result is below the settings, out of sight.
    if (result && matchMedia("(max-width: 860px)").matches)
      resultRef.current?.scrollIntoView({ block: "start" });
  }, [result]);
  const changed = output && output.submitted !== JSON.stringify(config);
  const synthetic = datasets.some((d) => datasetIds.includes(d.version_id) && d.origin === "synthetic");
  return (
    <>
      {runner.busy ? <div className="progress" role="progressbar" aria-label="Running" /> : null}
      <div className="page-head">
        <h1>{title}</h1>
        {hideRun ? null : (
          <div className="actions">
            <Button disabled={!output || runner.busy} onClick={() => setSaving(true)}>
              <Save size={14} /> Save experiment
            </Button>
            <Button
              variant="primary"
              disabled={runner.busy || !!blocked}
              title={blocked}
              onClick={() => runner.run(kind, config)}
            >
              <Play size={14} /> {runner.busy ? "Running" : runLabel}
            </Button>
          </div>
        )}
      </div>
      {above}
      <div className="workbench">
        <aside className="side panel" aria-label="Settings">
          <div className="body" style={{ paddingTop: 14 }}>
            {form}
          </div>
        </aside>
        <div className="stack" ref={resultRef}>
          {blocked ? <Callout>{blocked}</Callout> : null}
          <ErrorBox error={runner.error} />
          {children}
          {changed && !runner.busy ? (
            <Callout tone="warn">
              The settings have changed since this result. Run again to update it.
            </Callout>
          ) : null}
          {output ? (
            <div className={runner.busy ? "busy" : ""}>
              <ResultView
                kind={output.kind}
                result={output.result}
                config={output.config}
                synthetic={synthetic}
              />
            </div>
          ) : runner.error ? null : (
            empty
          )}
        </div>
      </div>
      {saving && output ? (
        <SaveExperiment output={output} suggestion={saveName} onClose={() => setSaving(false)} />
      ) : null}
    </>
  );
}
