import { useState, useMemo, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { Icon, I } from './Icons';
import { fmtEffort } from '@/state/events';
import { engine } from '@/state/engine';
import { downloadProjectZip, downloadMarkdownReport, downloadSingleFile } from '@/services/projectBundle';
import { HttpClient } from '@/api/client';
import { PRODUCT_NAME, USE_MOCK } from '@/config/env';
import { AssuranceView } from './AssuranceView';
import { speakSummary, stopSpeech } from '@/audio/speech';
import { normalizeLang } from '@/i18n/languages';

function Md({ text }: { text: string }) {
  const lines = text.split('\n');
  const nodes: JSX.Element[] = [];
  let inCode = false;
  let codeBuf: string[] = [];
  const flushCode = (key: string) => {
    if (codeBuf.length > 0) {
      nodes.push(
        <pre key={key} className="rounded-lg bg-ink/5 border border-ink/10 p-3 font-mono text-xs overflow-x-auto whitespace-pre-wrap rg-wrap">
          <code>{codeBuf.join('\n')}</code>
        </pre>,
      );
      codeBuf = [];
    }
  };
  lines.forEach((l, i) => {
    if (l.trim().startsWith('```')) {
      if (inCode) {
        flushCode(`code-${i}`);
        inCode = false;
      } else {
        inCode = true;
      }
      return;
    }
    if (inCode) {
      codeBuf.push(l);
      return;
    }
    if (l.startsWith('## ')) nodes.push(<h2 key={i} className="font-heading font-bold text-lg mt-4">{l.slice(3)}</h2>);
    else if (l.startsWith('# ')) nodes.push(<h1 key={i} className="font-heading font-bold text-xl mt-2">{l.slice(2)}</h1>);
    else if (l.startsWith('- ')) nodes.push(<li key={i} className="text-sm font-body ml-5 list-disc">{inline(l.slice(2))}</li>);
    else if (l.startsWith('> ')) nodes.push(<blockquote key={i} className="text-sm font-body border-l-2 pl-3 text-ink/80" style={{ borderColor: 'var(--accent)' }}>{inline(l.slice(2))}</blockquote>);
    else if (l.trim() === '') nodes.push(<div key={i} className="h-1" />);
    else nodes.push(<p key={i} className="text-sm font-body leading-relaxed">{inline(l)}</p>);
  });
  if (inCode) flushCode('code-end');
  return (
    <div lang="en" dir="auto" className="space-y-1.5 rg-wrap">
      {nodes}
    </div>
  );
}

function inline(s: string) {
  const parts = s.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((p, i) => {
    if (p.startsWith('**')) return <b key={i}>{p.slice(2, -2)}</b>;
    if (p.startsWith('`')) return <code key={i} className="font-mono text-xs bg-ink/8 rounded px-1 rg-wrap">{p.slice(1, -1)}</code>;
    return <span key={i}>{p}</span>;
  });
}

export function ReportView() {
  const { t, i18n } = useTranslation(['result', 'common']);
  const [speaking, setSpeaking] = useState(false);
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
        setDeliverablesError(err?.message ?? t('result:deliverablesFetchFailed'));
      });
  }, [open, isSimulation, currentRunId, localOutputDir, t]);

  const files = realFiles;
  const fileKeys = useMemo(() => Object.keys(files), [files]);

  if (!open || !report) return null;

  const isFailed =
    report.report_markdown.includes('(FAIL)') ||
    report.report_markdown.includes('`FAIL`') ||
    Object.values(tasks).some((tk) => tk.status === 'failed');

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
    doc.text(t('result:pdf.title', { product: PRODUCT_NAME }), 40, y); y += 26;
    doc.setTextColor('#2B2B2E'); doc.setFontSize(10); doc.setFont('helvetica', 'normal');
    doc.text(t('result:effortSummary', { effort: fmtEffort(report.effort_logical_s), real: (report.effort_real_s / 60).toFixed(1) }), 40, y); y += 24;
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
      y += 14; doc.setFont('helvetica', 'bold'); doc.setFontSize(12); doc.text(t('result:pdf.sources'), 40, y); y += 16;
      doc.setFont('helvetica', 'normal'); doc.setFontSize(9);
      for (const s of report.sources) {
        doc.text(`${s.verified ? '[verified]' : '[unverified]'} ${s.title} - ${s.url}`, 40, y, { maxWidth: W - 80 });
        y += 22;
      }
    }
    if (y > 640) { doc.addPage(); y = 60; }
    y += 10; doc.setFont('helvetica', 'bold'); doc.setFontSize(12); doc.text(t('result:pdf.orgChart'), 40, y); y += 16;
    doc.setFontSize(9); doc.setFont('helvetica', 'normal');
    for (const a of Object.values(agents)) {
      doc.text(`${'  '.repeat(a.role === 'manager' ? 0 : a.role === 'lead' ? 1 : 2)}- ${a.name} (${a.role}${a.department ? ', ' + a.department : ''}) - ${a.done ?? 0}`, 40, y);
      y += 13;
      if (y > 760) { doc.addPage(); y = 60; }
    }
    y += 10; doc.setFont('helvetica', 'bold'); doc.setFontSize(12); doc.text(t('result:pdf.taskTimeline'), 40, y); y += 16;
    doc.setFontSize(9); doc.setFont('helvetica', 'normal');
    for (const tk of Object.values(tasks)) {
      doc.text(`${tk.id}  ${tk.status.padEnd(8)} ${tk.description}`, 40, y, { maxWidth: W - 80 });
      y += 13;
      if (y > 760) { doc.addPage(); y = 60; }
    }
    doc.save(`${projectName}-report.pdf`);
    await wait(300);
    setBuilding(0);
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-ink/55 backdrop-blur-sm flex items-center justify-center p-2 sm:p-6"
      onClick={(e) => e.target === e.currentTarget && useStore.setState({ reportOpen: false })}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="report-dialog-title"
        className="w-full max-w-[880px] max-h-[92dvh] rounded-2xl bg-paper shadow-2xl border border-ink/15 overflow-hidden flex flex-col"
      >
        <div className="flex flex-wrap items-center gap-3 px-4 sm:px-6 py-3 sm:py-4 border-b border-ink/10 blueprint-grid">
          <div aria-hidden="true" className="w-2.5 h-8 rounded-full shrink-0" style={{ background: 'var(--accent)' }} />
          <div className="flex-1 min-w-[180px]">
            <h2 id="report-dialog-title" className="font-heading font-bold text-base sm:text-lg flex flex-wrap items-center gap-2">
              <span>{t('result:title')}</span>
              <span className={`text-xs px-2 py-0.5 rounded font-mono font-semibold ${isFailed ? 'bg-rose-500/15 text-rose-800' : 'bg-emerald-500/15 text-emerald-800'}`}>
                {isFailed ? t('result:statusFailed') : t('result:statusComplete')}
              </span>
            </h2>
            <p className="text-xs font-mono text-ink/70 rg-wrap">
              {t('result:effortSummary', {
                effort: fmtEffort(report.effort_logical_s),
                real: (report.effort_real_s / 60).toFixed(1),
              })}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => {
                if (speaking) {
                  stopSpeech();
                  setSpeaking(false);
                } else {
                  const lang = normalizeLang(i18n.resolvedLanguage || i18n.language);
                  const ok = speakSummary(`${t('result:title')}. ${report.report_markdown}`, lang);
                  setSpeaking(ok);
                }
              }}
              className="min-h-[44px] flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-ink text-xs font-heading border border-ink/20 bg-white hover:bg-ink/5"
            >
              <Icon d={speaking ? I.volumeOff : I.volume} size={14} />
              <span>{speaking ? t('result:stopSpeaking') : t('result:speakResult')}</span>
            </button>

            <button
              type="button"
              onClick={handleDownloadZip}
              disabled={zipping || fileKeys.length === 0}
              className="min-h-[44px] flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-white text-xs font-heading shadow-sm disabled:opacity-40"
              style={{ background: '#1d4ed8' }}
              title={t('result:zipTitle')}
            >
              <Icon d={I.download} size={14} />
              <span>{zipping ? t('result:zipping') : t('result:downloadZip')}</span>
            </button>

            <button
              type="button"
              onClick={() => downloadMarkdownReport(goal, report.report_markdown)}
              className="min-h-[44px] flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-ink text-xs font-heading bg-ink/8 hover:bg-ink/15"
              title={t('result:reportMdTitle')}
            >
              <Icon d={I.download} size={14} />
              <span>{t('result:reportMd')}</span>
            </button>

            <button
              type="button"
              onClick={exportPdf}
              disabled={building > 0}
              className="min-h-[44px] flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-white text-xs font-heading shadow-sm"
              style={{ background: 'var(--accent)' }}
            >
              <Icon d={I.download} size={14} />
              <span>{building === 0 ? t('result:exportPdf') : t('result:exportingPdf', { step: building })}</span>
            </button>

            <button
              type="button"
              onClick={() => useStore.setState({ reportOpen: false })}
              aria-label={t('common:actions.close')}
              className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-xl text-ink/70 hover:bg-ink/10"
            >
              <Icon d={I.x} size={18} />
            </button>
          </div>
        </div>

        <div className="px-4 sm:px-6 py-2.5 bg-amber-500/10 border-b border-amber-500/25 flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex flex-wrap items-center gap-2 text-ink/85 font-mono min-w-0 flex-1">
            <span className="font-semibold text-amber-900 shrink-0">{t('result:outputFolder')}</span>
            {localOutputDir ? (
              <span lang="en" className="bg-paper px-2 py-0.5 rounded border border-ink/15 rg-wrap">{localOutputDir}</span>
            ) : (
              <span className="text-ink/70 italic rg-wrap">
                {isSimulation ? t('result:outputDirSimulation') : t('result:outputDirNone')}
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2 shrink-0">
            {checkpoint?.branch && (
              <div className="flex flex-wrap items-center gap-1.5">
                <span lang="en" className="font-mono text-xs text-ink/75">{checkpoint.branch}</span>
                {branchStatus === 'idle' ? (
                  <>
                    <button
                      type="button"
                      onClick={() => { engine.runControl('merge_branch', checkpoint.branch); setBranchStatus('merged'); }}
                      className="min-h-[36px] px-2.5 py-1 rounded-lg bg-emerald-700 text-white text-xs font-heading"
                    >
                      {t('result:mergeBranch')}
                    </button>
                    <button
                      type="button"
                      onClick={() => { engine.runControl('discard_branch', checkpoint.branch); setBranchStatus('discarded'); }}
                      className="min-h-[36px] px-2.5 py-1 rounded-lg bg-rose-700 text-white text-xs font-heading"
                    >
                      {t('result:discardBranch')}
                    </button>
                  </>
                ) : (
                  <span className="font-mono text-xs px-2 py-0.5 rounded bg-ink/10">
                    {branchStatus === 'merged' ? t('result:branchMerged') : t('result:branchDiscarded')}
                  </span>
                )}
              </div>
            )}
            {localOutputDir && (
              <button
                type="button"
                onClick={handleCopyPath}
                className="min-h-[36px] text-xs font-heading font-semibold text-amber-900 underline decoration-dotted px-2 whitespace-nowrap shrink-0"
              >
                {copied ? t('result:pathCopied') : t('result:copyPath')}
              </button>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 px-4 sm:px-6 pt-2 border-b border-ink/15 text-xs font-heading font-medium" role="tablist">
          {([
            ['report', t('result:tabReport'), I.check],
            ['files', t('result:tabFiles', { count: fileKeys.length }), I.layers],
            ['assurance', t('result:tabAssurance'), I.shield],
          ] as const).map(([key, label, icon]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={activeTab === key}
              onClick={() => setActiveTab(key)}
              className={`min-h-[44px] pb-2 pt-2 px-2 border-b-2 transition-colors flex items-center gap-1.5 ${
                activeTab === key ? 'border-[var(--accent)] text-ink font-bold' : 'border-transparent text-ink/70 hover:text-ink'
              }`}
            >
              <Icon d={icon} size={14} />
              <span>{label}</span>
            </button>
          ))}
        </div>

        <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-4 sm:py-5">
          {activeTab === 'assurance' ? (
            <AssuranceView />
          ) : activeTab === 'report' ? (
            <div className="space-y-3">
              <span className="inline-block text-xs text-ink/65 font-body bg-ink/5 px-2 py-0.5 rounded">
                {t('common:originalLanguage')}
              </span>
              <Md text={report.report_markdown} />
              {report.sources.length > 0 && (
                <>
                  <h3 className="font-heading font-bold text-base mt-6 mb-2">{t('result:sourcesTitle')}</h3>
                  <div className="space-y-1.5">
                    {report.sources.map((s) => (
                      <div key={s.url} className="flex flex-wrap items-center gap-2 text-sm font-body">
                        <span className={`text-xs font-mono px-2 py-0.5 rounded ${s.verified ? 'bg-[#2f9e6e]/15 text-[#1a5c40]' : 'bg-ink/8 text-ink/70'}`}>
                          {s.verified ? t('result:verified') : t('result:unverified')}
                        </span>
                        <a href={s.url} target="_blank" rel="noreferrer" className="underline decoration-dotted text-ink/85 rg-wrap">
                          {s.title}
                        </a>
                      </div>
                    ))}
                  </div>
                </>
              )}
            </div>
          ) : fileKeys.length === 0 ? (
            <div className="min-h-[220px] flex flex-col items-center justify-center text-center border border-dashed border-ink/25 rounded-xl bg-ink/2 px-4 py-8">
              <p className="font-heading font-semibold text-sm text-ink/85">{t('result:noFilesTitle')}</p>
              <p className="font-body text-xs text-ink/70 mt-1 max-w-md rg-wrap">
                {deliverablesError
                  ? t('result:deliverablesLoadError', { error: deliverablesError })
                  : isSimulation
                    ? t('result:noFilesSimulation')
                    : t('result:noFilesBody')}
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-12 gap-4 md:h-[440px]">
              <div className="md:col-span-4 border border-ink/15 rounded-xl bg-ink/2 p-2 overflow-y-auto space-y-1 max-h-48 md:max-h-none">
                <div className="text-xs font-mono text-ink/65 px-2 py-1">{t('result:generatedFiles')}</div>
                {fileKeys.map((fk) => (
                  <button
                    key={fk}
                    type="button"
                    onClick={() => setSelectedFile(fk)}
                    className={`w-full min-h-[40px] text-left px-2.5 py-1.5 rounded-lg text-xs font-mono transition-colors truncate flex items-center gap-2 ${
                      selectedFile === fk ? 'bg-[var(--accent)] text-white font-bold' : 'text-ink/80 hover:bg-ink/5'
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

              <div className="md:col-span-8 border border-ink/15 rounded-xl bg-ink/5 flex flex-col overflow-hidden min-h-[260px]">
                <div className="px-3 py-2 border-b border-ink/15 flex flex-wrap items-center justify-between gap-2 bg-ink/3">
                  <span lang="en" className="font-mono text-xs text-ink/80 font-semibold rg-wrap">{selectedFile}</span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        navigator.clipboard.writeText(files[selectedFile] || '');
                        setCopied(true);
                        setTimeout(() => setCopied(false), 1500);
                      }}
                      className="min-h-[36px] text-xs font-mono px-2.5 py-1 rounded-lg bg-paper border border-ink/15 hover:bg-ink/5 text-ink"
                    >
                      {copied ? t('common:actions.copied') : t('result:copyCode')}
                    </button>
                    <button
                      type="button"
                      onClick={() => downloadSingleFile(selectedFile.split('/').pop() || 'file.txt', files[selectedFile] || '')}
                      className="min-h-[36px] text-xs font-mono px-2.5 py-1 rounded-lg bg-paper border border-ink/15 hover:bg-ink/5 text-ink flex items-center gap-1"
                    >
                      <Icon d={I.download} size={12} />
                      <span>{t('common:actions.save')}</span>
                    </button>
                  </div>
                </div>
                <pre lang="en" tabIndex={0} className="flex-1 p-3 sm:p-4 overflow-auto font-mono text-xs leading-relaxed text-ink bg-[#FAF7F2] select-text">
                  <code>{files[selectedFile] || t('result:selectFileHint')}</code>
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
