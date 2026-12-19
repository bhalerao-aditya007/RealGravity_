import { useEffect, useState } from 'react';
import { registerLiveAnnouncer } from '@/i18n';

/**
 * Hidden screen-reader live regions for polite status updates (language changes, info alerts)
 * and assertive announcements (danger/critical alerts).
 */
export function LiveAnnouncer() {
  const [politeMsg, setPoliteMsg] = useState('');
  const [assertiveMsg, setAssertiveMsg] = useState('');

  useEffect(() => {
    registerLiveAnnouncer((msg, priority = 'polite') => {
      if (priority === 'assertive') {
        setAssertiveMsg('');
        requestAnimationFrame(() => setAssertiveMsg(msg));
      } else {
        setPoliteMsg('');
        requestAnimationFrame(() => setPoliteMsg(msg));
      }
    });
    return () => registerLiveAnnouncer(null);
  }, []);

  return (
    <>
      <div
        role="status"
        aria-live="polite"
        aria-atomic="true"
        className="sr-only"
      >
        {politeMsg}
      </div>
      <div
        role="alert"
        aria-live="assertive"
        aria-atomic="true"
        className="sr-only"
      >
        {assertiveMsg}
      </div>
    </>
  );
}
