import { useState, useMemo, useEffect } from 'react';
import { useStore } from '@/state/store';
import { Icon, I } from './Icons';
import { fmtEffort } from '@/state/events';
import { engine } from '@/state/engine';
import { downloadProjectZip, downloadMarkdownReport, downloadSingleFile } from '@/services/projectBundle';
import { HttpClient } from '@/api/client';
import { PRODUCT_NAME, USE_MOCK } from '@/config/env';
import { AssuranceView } from './AssuranceView';

function Md({ text }: { text: string }) {
  const lines = text.split('\n');
  return (
    <div className="space-y-1.5">
      {lines.map((l, i) => {
        if (l.startsWith('## ')) return <h2 key={i} className="font-heading font-bold text-lg mt-4">{l.slice(3)}</h2>;
        if (l.startsWith('# ')) return <h1 key={i} className="font-heading font-bold text-2xl mt-2">{l.slice(2)}</h1>;
        if (l.startsWith('- ')) return <li key={i} className="text-sm font-body ml-5 list-disc">{inline(l.slice(2))}</li>;
        if (l.startsWith('> ')) return <blockquote key={i} className="text-sm font-body border-l-2 pl-3 text-ink/70" style={{ borderColor: 'var(--accent)' }}>{inline(l.slice(2))}</blockquote>;
        if (l.trim() === '') return <div key={i} className="h-1" />;
        return <p key={i} className="text-sm font-body leading-relaxed">{inline(l)}</p>;
      })}
    </div>
  );
}

function inline(s: string) {
  const parts = s.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((p, i) => {
    if (p.startsWith('**')) return <b key={i}>{p.slice(2, -2)}</b>;
    if (p.startsWith('`')) return <code key={i} className="font-mono text-xs bg-ink/8 rounded px-1">{p.slice(1, -1)}</code>;
    return <span key={i}>{p}</span>;
  });
}

export function ReportView() {
  const open = useStore((s) => s.reportOpen);
  const report = useStore((s) => s.report);
  const goal = useStore((s) => s.goal) || '';
  const agents = useStore((s) => s.agents);
  const tasks = useStore((s) => s.tasks);
  const checkpoint = useStore((s) => s.checkpoint);
  const currentRunId = useStore((s) => (s as any).currentRunId as string | undefined);
  const demoMode = useStore((s) => s.demoMode);
  const isSimulation = USE_MOCK || demoMode;
  const [branchStatus, setBranchStatus] = useState<'idle' | 'merged' | 'discarded'>('idle');

  const [activeTab, setActiveTab] = useState<'report' | 'files' | 'assurance'>('report');
  const [selectedFile, setSelectedFile] = useState<string>('');
  const [copied, setCopied] = useState(false);
  const [building, setBuilding] = useState(0);
  const [zipping, setZipping] = useState(false);

  const dirMatch = report?.report_markdown?.match(/\*\*Output Directory:\*\*\s*`([^`]+)`/);
  const firstSourceUrl = report?.sources?.[0]?.url ?? '';
  const localOutputDir = dirMatch
    ? dirMatch[1].trim()
    : (firstSourceUrl.startsWith('file://')
      ? decodeURIComponent(firstSourceUrl.replace(/^file:\/\/\/?/, '')).replace(/\/[^/]+$/, '').replace(/\//g, '\\')
      : '');
  const projectName = localOutputDir.split(/[\\/]/).filter(Boolean).pop() || `${PRODUCT_NAME}-Output`;

  const [realFiles, setRealFiles] = useState<Record<string, string>>({});
  const [deliverablesError, setDeliverablesError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    if (isSimulation) {
      setRealFiles({});
      setDeliverablesError(null);
      return;
    }
    const useRunId = Boolean(currentRunId && currentRunId !== 'local');
    if (!useRunId && !localOutputDir) {
      setRealFiles({});
      setDeliverablesError(null);
      return;
    }
    setDeliverablesError(null);
    new HttpClient()
      .getDeliverables(useRunId ? currentRunId! : localOutputDir, useRunId ? 'run_id' : 'dir')
      .then((d) => {
        if (d.files && Object.keys(d.files).length > 0) {
          setRealFiles(d.files);
          setSelectedFile(Object.keys(d.files)[0]);
        } else {
          setRealFiles({});
        }
      })
      .catch((err: any) => {
        setRealFiles({});
        setDeliverablesError(err?.message ?? 'Failed to load deliverables from control plane');
      });
  }, [open, isSimulation, currentRunId, localOutputDir]);

  const files = realFiles;
  const fileKeys = useMemo(() => Object.keys(files), [files]);

  if (!open || !report) return null;

  const isFailed =
    report.report_markdown.includes('(FAIL)') ||
    report.report_markdown.includes('`FAIL`') ||
    Object.values(tasks).some((t) => t.status === 'failed');

  const handleDownloadZip = async () => {
    setZipping(true);
    try {
      await downloadProjectZip(goal, files);
    } finally {
      setZipping(false);
    }
  };

  const handleCopyPath = () => {
    navigator.clipboard.writeText(localOutputDir);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const exportPdf = async () => {
    setBuilding(1);
    const { jsPDF } = await import('jspdf');
    await wait(350); setBuilding(2);
    await wait(350); setBuilding(3);
    const doc = new jsPDF({ unit: 'pt', format: 'a4' });
    const W = doc.internal.pageSize.getWidth();
    let y = 60;
    doc.setFont('helvetica', 'bold'); doc.setFontSize(22); doc.setTextColor('#E4572E');
    doc.text(`${PRODUCT_NAME} - Final Synthesis Report`, 40, y); y += 26;
    doc.setTextColor('#2B2B2E'); doc.setFontSize(10); doc.setFont('helvetica', 'normal');
    doc.text(`Organizational effort ${fmtEffort(report.effort_logical_s)} vs real time ${(report.effort_real_s / 60).toFixed(1)} min`, 40, y); y += 24;
    for (const line of report.report_markdown.split('\n')) {
      if (!line.trim()) { y += 8; continue; }
      const h = line.startsWith('## '), h1 = line.startsWith('# ');
      doc.setFont('helvetica', h || h1 ? 'bold' : 'normal');
      doc.setFontSize(h1 ? 15 : h ? 12 : 10);
      const text = line.replace(/^#+ /, '').replace(/^> /, '').replace(/\*\*/g, '').replace(/`/g, '');
      const wrapped = doc.splitTextToSize(text, W - 80) as string[];
      doc.text(wrapped, 40, y);
      y += wrapped.length * (h1 ? 20 : h ? 17 : 13) + 3;
      if (y > 760) { doc.addPage(); y = 60; }
    }
    if (report.sources.length) {
      y += 14; doc.setFont('helvetica', 'bold'); doc.setFontSize(12); doc.text('Sources', 40, y); y += 16;
      doc.setFont('helvetica', 'normal'); doc.setFontSize(9);
      for (const s of report.sources) {
        doc.text(`${s.verified ? '[verified]' : '[unverified]'} ${s.title} - ${s.url}`, 40, y, { maxWidth: W - 80 });
        y += 22;
      }
    }
    if (y > 640) { doc.addPage(); y = 60; }
    y += 10; doc.setFont('helvetica', 'bold'); doc.setFontSize(12); doc.text('Org chart', 40, y); y += 16;
    doc.setFontSize(9); doc.setFont('helvetica', 'normal');
    for (const a of Object.values(agents)) {
      doc.text(`${'  '.repeat(a.role === 'manager' ? 0 : a.role === 'lead' ? 1 : 2)}- ${a.name} (${a.role}${a.department ? ', ' + a.department : ''}) - ${a.done ?? 0} tasks done`, 40, y);
      y += 13;
      if (y > 760) { doc.addPage(); y = 60; }
    }
    y += 10; doc.setFont('helvetica', 'bold'); doc.setFontSize(12); doc.text('Task timeline', 40, y); y += 16;
    doc.setFontSize(9); doc.setFont('helvetica', 'normal');
    for (const t of Object.values(tasks)) {
      doc.text(`${t.id}  ${t.status.padEnd(8)} ${t.description}`, 40, y, { maxWidth: W - 80 });
      y += 13;
      if (y > 760) { doc.addPage(); y = 60; }
    }
    doc.save(`${projectName}-report.pdf`);
    await wait(300);
    setBuilding(0);
  };

  return (
    <div className="fixed inset-0 z-40 bg-ink/50 backdrop-blur-sm flex items-center justify-center p-6"
      onClick={(e) => e.target === e.currentTarget && useStore.setState({ reportOpen: false })}>
      <div className="w-[880px] max-w-full max-h-[88vh] rounded-2xl bg-paper shadow-2xl border border-ink/10 overflow-hidden flex flex-col">

        {/* Modal Header */}
        <div className="flex items-center gap-3 px-6 py-4 border-b border-ink/10 blueprint-grid">
          <div className="w-2.5 h-8 rounded-full" style={{ background: 'var(--accent)' }} />
          <div className="flex-1">
            <h2 className="font-heading font-bold text-lg flex items-center gap-2">
              Deliverables & Final Report
              <span className={`text-xs px-2 py-0.5 rounded font-mono font-medium ${isFailed ? 'bg-rose-500/15 text-rose-700' : 'bg-emerald-500/15 text-emerald-700'}`}>
                {isFailed ? 'FAILED' : 'COMPLETE'}
              </span>
            </h2>
            <p className="text-xs font-mono text-ink/50">
              Organizational effort {fmtEffort(report.effort_logical_s)} vs real time {(report.effort_real_s / 60).toFixed(1)} min
            </p>
          </div>

          {/* Action Download Buttons */}
          <div className="flex items-center gap-2">
            <button
              onClick={handleDownloadZip}
              disabled={zipping || fileKeys.length === 0}
              className="flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-white text-xs font-heading shadow-md transition-all hover:opacity-95 disabled:opacity-40"
              style={{ background: '#2563EB' }}
              title="Download full project source code as .ZIP"
            >
              <Icon d={I.download} size={13} />
              {zipping ? 'Zipping...' : 'Download Code (.ZIP)'}
            </button>

            <button
              onClick={() => downloadMarkdownReport(goal, report.report_markdown)}
              className="flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-ink/80 text-xs font-heading bg-ink/5 hover:bg-ink/10 transition-colors"
              title="Download report as Markdown (.md)"
            >
              <Icon d={I.download} size={13} />
              Report (.md)
            </button>

            <button
              onClick={exportPdf}
              disabled={building > 0}
              className="flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-white text-xs font-heading shadow-md transition-all"
              style={{ background: 'var(--accent)' }}
            >
              <Icon d={I.download} size={13} />
              {building === 0 ? 'Export PDF' : `Exporting ${building}/3`}
            </button>

            <button onClick={() => useStore.setState({ reportOpen: false })} className="p-1 text-ink/40 hover:text-ink">
              <Icon d={I.x} size={16} />
            </button>
          </div>
        </div>

        {/* Local Disk Location Banner */}
        <div className="px-6 py-2.5 bg-amber-500/10 border-b border-amber-500/20 flex items-center justify-between gap-3 text-xs">
          <div className="flex items-center gap-2 text-ink/80 font-mono min-w-0 flex-1">
            <span className="font-semibold text-amber-700 whitespace-nowrap shrink-0">Output Folder:</span>
            {localOutputDir ? (
              <span className="bg-paper px-2 py-0.5 rounded border border-ink/10 truncate max-w-[340px]" title={localOutputDir}>{localOutputDir}</span>
            ) : (
              <span className="text-ink/55 italic truncate">
                {isSimulation ? 'Simulation mode — no files written to disk (set VITE_USE_MOCK=false for live runs)' : 'No local output directory recorded for this run'}
              </span>
            )}
          </div>
          <div className="flex items-center gap-3 shrink-0">
            {checkpoint?.branch && (
              <div className="flex items-center gap-1.5 shrink-0">
                <span className="font-mono text-[10px] text-ink/60 whitespace-nowrap">{checkpoint.branch}</span>
                {branchStatus === 'idle' ? (
                  <>
                    <button
                      onClick={() => { engine.runControl('merge_branch', checkpoint.branch); setBranchStatus('merged'); }}
                      className="px-2 py-0.5 rounded bg-emerald-600 text-white text-[11px] font-heading hover:opacity-90 whitespace-nowrap"
                    >
                      Merge Branch
                    </button>
                    <button
                      onClick={() => { engine.runControl('discard_branch', checkpoint.branch); setBranchStatus('discarded'); }}
                      className="px-2 py-0.5 rounded bg-rose-600 text-white text-[11px] font-heading hover:opacity-90 whitespace-nowrap"
                    >
                      Discard
                    </button>
                  </>
                ) : (
                  <span className="font-mono text-[10px] uppercase px-1.5 py-0.5 rounded bg-ink/10 whitespace-nowrap">{branchStatus}</span>
                )}
              </div>
            )}
            {localOutputDir && (
              <button
                onClick={handleCopyPath}
                className="text-[11px] font-heading font-medium text-amber-800 hover:text-amber-950 underline decoration-dotted whitespace-nowrap shrink-0"
              >
                {copied ? 'Path Copied!' : 'Copy Local Path'}
              </button>
            )}
          </div>
        </div>

        {/* Tab Selector */}
        <div className="flex items-center gap-4 px-6 pt-3 border-b border-ink/10 text-xs font-heading font-medium">
          <button
            onClick={() => setActiveTab('report')}
            className={`pb-2.5 border-b-2 transition-colors flex items-center gap-1.5 ${
              activeTab === 'report' ? 'border-[var(--accent)] text-ink font-bold' : 'border-transparent text-ink/50 hover:text-ink'
            }`}
          >
            <Icon d={I.check} size={13} />
            Executive Synthesis Report
          </button>
          <button
            onClick={() => setActiveTab('files')}
            className={`pb-2.5 border-b-2 transition-colors flex items-center gap-1.5 ${
              activeTab === 'files' ? 'border-[var(--accent)] text-ink font-bold' : 'border-transparent text-ink/50 hover:text-ink'
            }`}
          >
            <Icon d={I.layers} size={13} />
            Project Deliverables & Source Code ({fileKeys.length} files)
          </button>
          <button
            onClick={() => setActiveTab('assurance')}
            className={`pb-2.5 border-b-2 transition-colors flex items-center gap-1.5 ${
              activeTab === 'assurance' ? 'border-[var(--accent)] text-ink font-bold' : 'border-transparent text-ink/50 hover:text-ink'
            }`}
          >
            <Icon d={I.shield} size={13} />
            Assurance Case & Defeaters
          </button>
        </div>

        {/* Tab Content Body */}
        <div className="flex-1 overflow-y-auto px-8 py-5">
          {activeTab === 'assurance' ? (
            <AssuranceView />
          ) : activeTab === 'report' ? (
            <div>
              <Md text={report.report_markdown} />
              {report.sources.length > 0 && (
                <>
                  <h3 className="font-heading font-bold text-base mt-6 mb-2">Sources & References</h3>
                  <div className="space-y-1.5">
                    {report.sources.map((s) => (
                      <div key={s.url} className="flex items-center gap-2 text-sm font-body">
                        <span className={`text-[10px] font-mono px-1.5 py-0.5 rounded ${s.verified ? 'bg-[#2f9e6e]/15 text-[#20714f]' : 'bg-ink/8 text-ink/50'}`}>
                          {s.verified ? 'verified' : 'unverified'}
                        </span>
                        <a href={s.url} target="_blank" rel="noreferrer" className="underline decoration-dotted text-ink/80">{s.title}</a>
                      </div>
                    ))}
                  </div>
                </>
              )}
            </div>
          ) : fileKeys.length === 0 ? (
            <div className="h-[240px] flex flex-col items-center justify-center text-center border border-dashed border-ink/15 rounded-xl bg-ink/2 px-6">
              <p className="font-heading font-semibold text-sm text-ink/75">No files produced in this run</p>
              <p className="font-body text-xs text-ink/50 mt-1 max-w-md">
                {deliverablesError
                  ? `Could not load deliverables: ${deliverablesError}`
                  : isSimulation
                    ? 'You are running in SIMULATION mode (fake events only). Set VITE_USE_MOCK=false and start the backend control plane to generate real project files.'
                    : 'Deliverables appear here only when the control plane produces real verified workspace files.'}
              </p>
            </div>
          ) : (
            /* Deliverables / Source Code Tab */
            <div className="grid grid-cols-12 gap-4 h-[440px]">
              {/* File list sidebar */}
              <div className="col-span-4 border border-ink/10 rounded-xl bg-ink/2 p-2 overflow-y-auto space-y-1">
                <div className="text-[10px] font-mono uppercase tracking-wider text-ink/40 px-2 py-1">Generated Files</div>
                {fileKeys.map((fk) => (
                  <button
                    key={fk}
                    onClick={() => setSelectedFile(fk)}
                    className={`w-full text-left px-2.5 py-1.5 rounded-lg text-xs font-mono transition-colors truncate flex items-center gap-2 ${
                      selectedFile === fk ? 'bg-[var(--accent)] text-white font-bold' : 'text-ink/75 hover:bg-ink/5'
                    }`}
                  >
                    <span>
                      {fk.endsWith('.py') ? 'PY'
                        : fk.endsWith('.tsx') || fk.endsWith('.ts') ? 'TS'
                        : fk.endsWith('.jsx') || fk.endsWith('.js') ? 'JS'
                        : fk.endsWith('.html') ? 'HTML'
                        : fk.endsWith('.css') ? 'CSS'
                        : fk.endsWith('.json') ? '{}'
                        : fk.endsWith('.md') ? 'MD'
                        : 'TXT'}
                    </span>
                    <span className="truncate">{fk}</span>
                  </button>
                ))}
              </div>

              {/* Code viewer pane */}
              <div className="col-span-8 border border-ink/10 rounded-xl bg-ink/5 flex flex-col overflow-hidden">
                <div className="px-3 py-2 border-b border-ink/10 flex items-center justify-between bg-ink/3">
                  <span className="font-mono text-xs text-ink/70 font-semibold">{selectedFile}</span>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => {
                        navigator.clipboard.writeText(files[selectedFile] || '');
                        setCopied(true);
                        setTimeout(() => setCopied(false), 1500);
                      }}
                      className="text-[11px] font-mono px-2 py-0.5 rounded bg-paper border border-ink/10 hover:bg-ink/5 text-ink/70"
                    >
                      {copied ? 'Copied!' : 'Copy Code'}
                    </button>
                    <button
                      onClick={() => downloadSingleFile(selectedFile.split('/').pop() || 'file.txt', files[selectedFile] || '')}
                      className="text-[11px] font-mono px-2 py-0.5 rounded bg-paper border border-ink/10 hover:bg-ink/5 text-ink/70 flex items-center gap-1"
                    >
                      <Icon d={I.download} size={11} />
                      Save
                    </button>
                  </div>
                </div>
                <pre className="flex-1 p-4 overflow-auto font-mono text-xs leading-relaxed text-ink/90 bg-[#FAF7F2] select-text">
                  <code>{files[selectedFile] || '// Select a file to view code'}</code>
                </pre>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
