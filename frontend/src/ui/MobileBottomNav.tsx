import { useTranslation } from 'react-i18next';
import { useStore } from '@/state/store';
import { Icon, I } from './Icons';

interface MobileBottomNavProps {
  alertCount?: number;
  onOpenAlerts?: () => void;
  onTogglePr?: () => void;
  onToggleAdmin?: () => void;
}

/**
 * Thumb-reachable bottom navigation bar shown exclusively on viewports <= 767px.
 * Respects safe-area insets and enforces >= 44×44 px touch targets.
 */
export function MobileBottomNav({
  alertCount = 0,
  onOpenAlerts,
  onTogglePr,
  onToggleAdmin,
}: MobileBottomNavProps) {
  const { t } = useTranslation(['common', 'run', 'office']);
  const appMode = useStore((s) => s.appMode);
  const drawerOpen = useStore((s) => s.drawerOpen);
  const report = useStore((s) => s.report);

  return (
    <nav
      aria-label={t('common:nav.mainNav')}
      className="md:hidden fixed bottom-0 inset-x-0 z-30 border-t border-ink/15 bg-paper/98 backdrop-blur-md flex items-stretch justify-around px-1 pt-1 rg-safe-bottom shadow-lg"
    >
      <button
        type="button"
        onClick={() => useStore.setState({ phase: 'landing', drawerOpen: false, inspectorOpen: false })}
        className="flex-1 min-h-[48px] flex flex-col items-center justify-center gap-0.5 text-[11px] font-heading text-ink/85 hover:text-ink px-1"
      >
        <Icon d={I.home} size={18} />
        <span className="truncate max-w-full">{t('common:nav.newTask')}</span>
      </button>

      <button
        type="button"
        onClick={() => useStore.setState({ drawerOpen: !drawerOpen, inspectorOpen: false })}
        className={`flex-1 min-h-[48px] flex flex-col items-center justify-center gap-0.5 text-[11px] font-heading px-1 ${
          drawerOpen ? 'font-bold text-[#c2410c]' : 'text-ink/85'
        }`}
      >
        <Icon d={appMode === 'swarm' ? I.users : I.chart} size={18} />
        <span className="truncate max-w-full">{appMode === 'swarm' ? t('common:modes.swarm') : t('common:nav.team')}</span>
      </button>

      {onOpenAlerts && (
        <button
          type="button"
          onClick={onOpenAlerts}
          className="relative flex-1 min-h-[48px] flex flex-col items-center justify-center gap-0.5 text-[11px] font-heading text-ink/85 px-1"
        >
          <span className="relative">
            <Icon d={I.bell} size={18} />
            {alertCount > 0 && (
              <span className="absolute -top-1.5 -right-2 min-w-[16px] h-4 px-1 rounded-full bg-[#b91c1c] text-white text-[10px] font-bold flex items-center justify-center">
                {alertCount}
              </span>
            )}
          </span>
          <span className="truncate max-w-full">{t('common:nav.alerts')}</span>
        </button>
      )}

      {onTogglePr && (
        <button
          type="button"
          onClick={onTogglePr}
          className="flex-1 min-h-[48px] flex flex-col items-center justify-center gap-0.5 text-[11px] font-heading text-ink/85 px-1"
        >
          <Icon d={I.code} size={18} />
          <span className="truncate max-w-full">{t('run:workspace.prCiButton')}</span>
        </button>
      )}

      <button
        type="button"
        onClick={() => {
          if (report) useStore.setState({ reportOpen: true });
          else if (onToggleAdmin) onToggleAdmin();
          else useStore.setState({ settingsOpen: true });
        }}
        className="flex-1 min-h-[48px] flex flex-col items-center justify-center gap-0.5 text-[11px] font-heading text-ink/85 px-1"
      >
        <Icon d={report ? I.download : I.settings} size={18} />
        <span className="truncate max-w-full">{report ? t('office:toolbar.export') : t('common:nav.settings')}</span>
      </button>
    </nav>
  );
}
