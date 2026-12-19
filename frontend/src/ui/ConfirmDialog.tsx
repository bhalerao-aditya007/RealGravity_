import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';

interface ConfirmDialogProps {
  open: boolean;
  title: string;
  body: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  hideCancel?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

/**
 * Accessible in-app replacement for native window.confirm() and window.alert().
 * Traps Escape, moves initial focus to cancel (safest) or confirm, and uses ≥ 44px targets.
 */
export function ConfirmDialog({
  open,
  title,
  body,
  confirmLabel,
  cancelLabel,
  danger = false,
  hideCancel = false,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const { t } = useTranslation('common');
  const primaryRef = useRef<HTMLButtonElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const prev = document.activeElement as HTMLElement | null;
    (danger && !hideCancel ? cancelRef.current : primaryRef.current)?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        onCancel();
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => {
      window.removeEventListener('keydown', onKey, true);
      prev?.focus?.();
    };
  }, [open, danger, hideCancel, onCancel]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center bg-black/50 backdrop-blur-sm p-4"
      onClick={(e) => e.target === e.currentTarget && onCancel()}
    >
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="rg-confirm-title"
        aria-describedby="rg-confirm-body"
        className="w-full max-w-md rounded-2xl bg-paper border-2 border-ink/20 shadow-2xl p-5 space-y-4 text-ink"
      >
        <h2 id="rg-confirm-title" className="font-heading font-bold text-lg">
          {title}
        </h2>
        <p id="rg-confirm-body" className="font-body text-sm text-ink/80 leading-relaxed">
          {body}
        </p>
        <div className="flex flex-wrap justify-end gap-2 pt-2">
          {!hideCancel && (
            <button
              ref={cancelRef}
              type="button"
              onClick={onCancel}
              className="min-h-[44px] min-w-[44px] rounded-xl border border-ink/20 bg-white px-4 py-2 text-sm font-heading font-medium text-ink hover:bg-ink/5"
            >
              {cancelLabel ?? t('actions.cancel')}
            </button>
          )}
          <button
            ref={primaryRef}
            type="button"
            onClick={onConfirm}
            className={`min-h-[44px] min-w-[44px] rounded-xl px-4 py-2 text-sm font-heading font-semibold text-white ${
              danger ? 'bg-[#b91c1c] hover:bg-[#991b1b]' : ''
            }`}
            style={danger ? undefined : { background: 'var(--accent)' }}
          >
            {confirmLabel ?? t('actions.confirm')}
          </button>
        </div>
      </div>
    </div>
  );
}
