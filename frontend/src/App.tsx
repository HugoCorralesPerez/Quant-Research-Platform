import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import {
  BookOpenText,
  BrainCircuit,
  CandlestickChart,
  ChartNoAxesCombined,
  Dices,
  FileText,
  FlaskConical,
  Gauge,
  LayoutDashboard,
  PieChart,
  Search,
  Settings2,
  SlidersHorizontal,
  type LucideIcon,
} from "lucide-react";
import { Component, lazy, Suspense, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  createBrowserRouter,
  Link,
  NavLink,
  Outlet,
  RouterProvider,
  useLocation,
  useNavigate,
} from "react-router";
import { api, useDatasets } from "./lib/api";
import type { ExperimentSummary, InvestigationSummary, SystemInfo } from "./lib/types";
import { Button } from "./ui/controls";
import { Callout, Empty } from "./ui/feedback";

interface Section {
  path: string;
  code: string;
  name: string;
  icon: LucideIcon;
  split?: boolean;
}
export const SECTIONS: Section[] = [
  { path: "/", code: "OV", name: "Overview", icon: LayoutDashboard },
  { path: "/market", code: "MD", name: "Market Data", icon: CandlestickChart, split: true },
  { path: "/research", code: "RW", name: "Research", icon: BookOpenText },
  { path: "/strategies", code: "SL", name: "Strategy Lab", icon: SlidersHorizontal, split: true },
  { path: "/backtesting", code: "BT", name: "Backtesting", icon: ChartNoAxesCombined },
  { path: "/portfolio", code: "PF", name: "Portfolio Lab", icon: PieChart },
  { path: "/risk", code: "RC", name: "Risk Center", icon: Gauge },
  { path: "/monte-carlo", code: "MC", name: "Monte Carlo", icon: Dices },
  { path: "/ml", code: "ML", name: "ML Research", icon: BrainCircuit },
  { path: "/experiments", code: "EX", name: "Experiments", icon: FlaskConical, split: true },
  { path: "/reports", code: "RP", name: "Reports", icon: FileText },
  { path: "/settings", code: "ST", name: "Settings", icon: Settings2 },
];

export interface Command {
  code: string;
  label: string;
  kind: string;
  to: string;
}
/** Exact codes first, then names that start with the text, then names that contain it. */
export function rankCommands(commands: Command[], query: string): Command[] {
  const q = query.trim().toLowerCase();
  if (!q) return commands.slice(0, SECTIONS.length);
  const score = (c: Command) => {
    const label = c.label.toLowerCase();
    if (c.code.toLowerCase() === q) return 0;
    if (label.startsWith(q)) return 1;
    if (c.code.toLowerCase().startsWith(q)) return 2;
    return q.split(/\s+/).every((w) => `${c.code} ${label} ${c.kind}`.toLowerCase().includes(w)) ? 3 : 9;
  };
  return commands
    .map((c) => ({ c, s: score(c) }))
    .filter((x) => x.s < 9)
    .sort((a, b) => a.s - b.s)
    .slice(0, 30)
    .map((x) => x.c);
}

function CommandPalette({ onClose }: { onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const { data: datasets = [] } = useDatasets();
  const { data: experiments = [] } = useQuery({
    queryKey: ["experiments", ""],
    queryFn: () => api.get<ExperimentSummary[]>("/experiments"),
  });
  const { data: investigations = [] } = useQuery({
    queryKey: ["investigations"],
    queryFn: () => api.get<InvestigationSummary[]>("/investigations"),
  });
  const commands = useMemo<Command[]>(
    () => [
      ...SECTIONS.map((s) => ({ code: s.code, label: s.name, kind: "Section", to: s.path })),
      { code: "", label: "Import a file", kind: "Action", to: "/market?import=1" },
      { code: "", label: "New complete study", kind: "Action", to: "/research?study=1" },
      ...datasets.map((d) => ({
        code: d.symbol,
        label: d.name,
        kind: `Dataset, ${d.frequency}`,
        to: `/market/${d.version_id}`,
      })),
      ...investigations.map((i) => ({
        code: "",
        label: i.title,
        kind: "Investigation",
        to: `/research/${i.id}`,
      })),
      ...experiments.map((e) => ({
        code: `#${e.id}`,
        label: e.name,
        kind: e.kind_label,
        to: `/experiments/${e.id}`,
      })),
    ],
    [datasets, experiments, investigations],
  );
  const matches = rankCommands(commands, query);
  useEffect(() => {
    const el = ref.current;
    el?.showModal();
    return () => el?.close();
  }, []);
  const open = (c: Command | undefined) => {
    if (!c) return;
    onClose();
    void navigate(c.to);
  };
  return (
    <dialog ref={ref} className="command" aria-label="Go to" onCancel={onClose}>
      <input
        role="combobox"
        aria-expanded
        aria-controls="command-list"
        aria-activedescendant={matches[index] ? `command-${index}` : undefined}
        aria-label="Search sections, datasets and experiments"
        placeholder="Type a code, a symbol or a name"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setIndex(0);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") setIndex(Math.min(index + 1, matches.length - 1));
          else if (e.key === "ArrowUp") setIndex(Math.max(index - 1, 0));
          else if (e.key === "Enter") open(matches[index]);
          else return;
          e.preventDefault();
        }}
      />
      <ul id="command-list" role="listbox" aria-label="Results">
        {matches.map((c, i) => (
          // The input handles the keyboard, as in any combobox.
          // eslint-disable-next-line jsx-a11y/click-events-have-key-events
          <li
            key={`${c.to}-${c.code}`}
            id={`command-${i}`}
            role="option"
            aria-selected={i === index}
            ref={(el) => {
              if (el && i === index) el.scrollIntoView?.({ block: "nearest" });
            }}
            onMouseMove={() => i !== index && setIndex(i)}
            onClick={() => open(c)}
          >
            <span className="code">{c.code}</span>
            {c.label}
            <span className="kind">{c.kind}</span>
          </li>
        ))}
        {matches.length ? null : <li>No section, dataset or experiment matches “{query}”.</li>}
      </ul>
    </dialog>
  );
}

function Shell() {
  const [palette, setPalette] = useState(false);
  const { pathname } = useLocation();
  const section = SECTIONS.find((s) => s.path !== "/" && pathname.startsWith(s.path)) ?? SECTIONS[0]!;
  const { data: system, isError } = useQuery({
    queryKey: ["system"],
    queryFn: () => api.get<SystemInfo>("/system"),
    refetchInterval: 60_000,
    retry: 1,
  });
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const typing = (e.target as HTMLElement).closest("input, textarea, select");
      if ((e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !typing)) {
        e.preventDefault();
        setPalette(true);
      }
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, []);
  useEffect(() => {
    document.title = `${section.name} · QRP`;
    document.querySelector(".rail a.active")?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [section]);
  return (
    <div className="shell">
      <Link to="/" className="brand">
        <img src="/mark.svg" alt="" />
        <span>
          Quant Research
          <br />
          Platform
        </span>
      </Link>
      <div className="topbar">
        <button type="button" className="command-open" onClick={() => setPalette(true)}>
          <Search size={14} aria-hidden />
          Go to a section, dataset or experiment
          <kbd>/</kbd>
        </button>
        <span className="context">
          {system ? (
            <>
              Local server, version {system.code.package}
              {system.code.commit ? `, commit ${system.code.commit.slice(0, 7)}` : ""}
              {system.code.dirty ? " with local changes" : ""}
            </>
          ) : isError ? (
            "Server not answering"
          ) : null}
        </span>
      </div>
      <nav className="rail" aria-label="Sections">
        <ul>
          {SECTIONS.map((s) => (
            <li key={s.path} className={s.split ? "split" : ""}>
              <NavLink to={s.path} end={s.path === "/"}>
                <s.icon size={16} aria-hidden />
                {s.name}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
      <main>
        {isError ? (
          <div style={{ marginBottom: 14 }}>
            <Callout tone="bad">
              The server is not answering. Start it with <code>qrp serve</code>.
            </Callout>
          </div>
        ) : null}
        <Boundary key={pathname}>
          <Suspense fallback={<div className="progress" />}>
            <Outlet />
          </Suspense>
        </Boundary>
      </main>
      {palette ? <CommandPalette onClose={() => setPalette(false)} /> : null}
    </div>
  );
}

/** Every build renames the page files, so a tab from an earlier build cannot load the rest. */
const outdated = (e: Error) => /dynamically imported module|module script failed/i.test(e.message);

class Boundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  override state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  override render() {
    return this.state.error ? (
      <Empty title="This section could not be shown">
        <p>
          {outdated(this.state.error)
            ? "The application was updated while this page was open. Reload it to continue."
            : this.state.error.message}
        </p>
        <Button
          onClick={() =>
            outdated(this.state.error!) ? window.location.reload() : this.setState({ error: null })
          }
        >
          {outdated(this.state.error) ? "Reload" : "Try again"}
        </Button>
      </Empty>
    ) : (
      this.props.children
    );
  }
}

const page = (load: () => Promise<{ default: () => ReactNode }>) => {
  const Page = lazy(load);
  return <Page />;
};
const router = createBrowserRouter([
  {
    element: <Shell />,
    children: [
      { index: true, element: page(() => import("./pages/Overview")) },
      { path: "market/:id?", element: page(() => import("./pages/Market")) },
      { path: "research/:id?", element: page(() => import("./pages/Research")) },
      { path: "strategies", element: page(() => import("./pages/Strategies")) },
      { path: "backtesting", element: page(() => import("./pages/Backtesting")) },
      { path: "portfolio", element: page(() => import("./pages/Portfolio")) },
      { path: "risk", element: page(() => import("./pages/Risk")) },
      { path: "monte-carlo", element: page(() => import("./pages/MonteCarlo")) },
      { path: "ml", element: page(() => import("./pages/MachineLearning")) },
      { path: "experiments/:id?", element: page(() => import("./pages/Experiments")) },
      { path: "reports", element: page(() => import("./pages/Reports")) },
      { path: "settings", element: page(() => import("./pages/Settings")) },
      {
        path: "*",
        element: (
          <Empty title="This page does not exist">
            <Link to="/">Go to the overview</Link>
          </Empty>
        ),
      },
    ],
  },
]);

const client = new QueryClient({
  defaultOptions: { queries: { staleTime: 30_000, refetchOnWindowFocus: false, retry: 1 } },
});
export function App() {
  return (
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
}
