import { useMemo, useRef, useState, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { Icon, I } from './Icons';
import { managerAgent } from '@/sim/managerAgent';
import { haltEntireSystem } from '@/state/engine';
import VoiceButton from './VoiceButton';
import { formatNumber } from '@/i18n/format';

export function EventLog() {
  const { t } = useTranslation('run');
  const log = useStore((s) => s.log);
  const [filter, setFilter] = useState('');
  const [open, setOpen] = useState(false);
  const [autoScroll, setAutoScroll] = useState(true);
  const [managerInput, setManagerInput] = useState('');
  const [isProcessing, setIsProcessing] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);

  const filtered = useMemo(() => {
    if (!filter) return log;
    const f = filter.toLowerCase();
    return log.filter((l) => l.text.toLowerCase().includes(f) || l.type.includes(f));
  }, [log, filter]);

  useEffect(() => {
    if (autoScroll && open && boxRef.current) boxRef.current.scrollTop = boxRef.current.scrollHeight;
  }, [filtered.length, autoScroll, open]);

  const sendCommand = async (rawText?: string) => {
    const text = (rawText ?? managerInput).trim();
    if (!text || isProcessing) return;
    setManagerInput('');

    if (/^(stop|halt|cancel|emergency stop|freeze all|stop all)$/i.test(text.trim())) {
      await haltEntireSystem();
      return;
    }
    setIsProcessing(true);

    const s = useStore.getState();
    const now = s.simClock || '10:00';
    useStore.setState({
      log: [
        ...s.log,
        { id: Date.now(), ts_sim: now, type: 'user.directive', text: `You → Diya: "${text}"` },
      ],
    });

    try {
      await managerAgent.processDirective(text);
    } finally {
      setIsProcessing(false);
    }
  };

  return (
    <section
      aria-label={t('workspace.eventLog', { count: log.length })}
      className={`border-t border-ink/15 bg-[#FAF7F2]/95 backdrop-blur-md relative z-10 transition-all ${
        open ? 'h-56 md:h-44 flex flex-col' : ''
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 border-b border-ink/10">
        <div className="flex items-center gap-2 flex-wrap min-w-0">
          <button
            type="button"
            onClick={() => setOpen(!open)}
            aria-expanded={open}
            className="min-h-[44px] flex items-center gap-1.5 text-xs font-heading font-semibold text-ink hover:text-ink/80 px-1"
          >
            <Icon d={open ? I.chevronDown : I.chevronUp} size={14} />
            <span>{t('workspace.eventLog', { count: formatNumber(log.length) })}</span>
          </button>
          <label htmlFor="event-filter" className="sr-only">{t('controls.filterPlaceholder')}</label>
          <input
            id="event-filter"
            type="text"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder={t('controls.filterPlaceholder')}
            className="hidden sm:block min-h-[36px] w-28 rounded-lg border border-ink/20 bg-paper px-2 text-xs font-mono text-ink placeholder-ink/60 focus:border-[var(--accent)]"
          />
          <label className="hidden sm:flex items-center gap-1 text-xs font-mono text-ink/75 cursor-pointer min-h-[36px]">
            <input
              type="checkbox"
              checked={autoScroll}
              onChange={(e) => setAutoScroll(e.target.checked)}
              className="w-4 h-4 accent-[var(--accent)]"
            />
            <span>{t('controls.follow')}</span>
          </label>
        </div>

        <div className="flex items-center gap-2 flex-1 min-w-[200px] max-w-xl justify-end">
          <div className="flex items-center gap-1.5 bg-paper border border-ink/20 rounded-xl px-2 py-0.5 shadow-sm w-full max-w-md min-w-0">
            <span aria-hidden="true" className="w-2 h-2 rounded-full bg-emerald-600 shrink-0" />
            <label htmlFor="diya-input" className="sr-only">{t('workspace.directiveLabel')}</label>
            <input
              id="diya-input"
              type="text"
              value={managerInput}
              onChange={(e) => setManagerInput(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && sendCommand()}
              placeholder={isProcessing ? t('workspace.directiveBusy') : t('workspace.directivePlaceholder')}
              disabled={isProcessing}
              enterKeyHint="send"
              className="w-full min-h-[40px] bg-transparent text-base md:text-xs font-body text-ink placeholder-ink/55 focus:outline-none min-w-0"
            />
            <VoiceButton onTranscript={(tr) => setManagerInput((prev) => (prev ? prev + ' ' + tr : tr))} />
            <button
              type="button"
              onClick={() => sendCommand()}
              disabled={!managerInput.trim() || isProcessing}
              className="min-h-[40px] px-3 py-1 rounded-lg text-xs font-heading font-semibold text-white disabled:opacity-40 shrink-0"
              style={{ background: 'var(--accent)' }}
            >
              {t('common:actions.send')}
            </button>
          </div>

          <div className="hidden lg:flex items-center gap-1 shrink-0">
            <button
              type="button"
              onClick={() => sendCommand('where are the output files ? which i can download like the codes and other thing you gave')}
              className="min-h-[36px] text-xs font-heading font-medium px-2.5 py-1 rounded-lg border border-ink/15 bg-paper hover:bg-ink/5 text-blue-700"
              title={t('controls.getFilesTitle')}
            >
              {t('controls.getFiles')}
            </button>
            <button
              type="button"
              onClick={() => sendCommand('can you share one insights you saw while the project')}
              className="min-h-[36px] text-xs font-heading font-medium px-2.5 py-1 rounded-lg border border-ink/15 bg-paper hover:bg-ink/5 text-ink/80"
              title={t('controls.insightsTitle')}
            >
              {t('controls.insights')}
            </button>
            <button
              type="button"
              onClick={() => sendCommand('continue with next phase')}
              className="min-h-[36px] text-xs font-heading font-medium px-2.5 py-1 rounded-lg border border-ink/15 bg-paper hover:bg-ink/5 text-ink/80"
              title={t('controls.continueTitle')}
            >
              {t('controls.continue')}
            </button>
            <button
              type="button"
              onClick={() => haltEntireSystem()}
              className="min-h-[36px] text-xs font-heading font-bold px-2.5 py-1 rounded-lg border border-red-600/40 bg-red-50 hover:bg-red-100 text-red-700 flex items-center gap-1"
              title={t('controls.stopAllTitle')}
            >
              <Icon d={I.stopHand} size={13} />
              <span>{t('controls.stopAll')}</span>
            </button>
          </div>
        </div>
      </div>

      {open && (
        <div ref={boxRef} tabIndex={0} className="flex-1 overflow-y-auto px-3 sm:px-4 py-2 font-mono text-xs select-text">
          {filtered.length === 0 ? (
            <div className="text-ink/65 py-4 text-center">{t('workspace.noEvents')}</div>
          ) : (
            filtered.map((e) => {
              const isDirective = e.type === 'user.directive';
              const isManagerResp = e.type === 'manager.response';
              return (
                <div
                  key={e.id}
                  className={`py-1 leading-relaxed flex flex-wrap sm:flex-nowrap items-start gap-2 ${
                    isDirective
                      ? 'bg-amber-500/10 -mx-3 px-3 font-semibold text-amber-950 border-l-2 border-amber-600'
                      : isManagerResp
                      ? 'bg-emerald-500/10 -mx-3 px-3 font-semibold text-emerald-950 border-l-2 border-emerald-600'
                      : 'hover:bg-ink/5'
                  }`}
                >
                  <span className="text-ink/65 shrink-0 select-none w-10 text-xs font-sans">{e.ts_sim}</span>
                  <span
                    className={`text-xs font-bold shrink-0 w-28 truncate ${
                      isDirective ? 'text-amber-800' : isManagerResp ? 'text-emerald-800' : 'text-ink/70'
                    }`}
                  >
                    {e.type}
                  </span>
                  <span lang="en" dir="auto" className="flex-1 min-w-0 rg-wrap text-ink/85">{e.text}</span>
                </div>
              );
            })
          )}
        </div>
      )}
    </section>
  );
}
