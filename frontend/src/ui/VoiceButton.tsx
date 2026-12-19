import { useState, useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { VoiceInput } from '../services/voiceInput';

interface VoiceButtonProps {
  onTranscript: (text: string) => void;
  className?: string;
  size?: 'sm' | 'md' | 'lg';
}

export default function VoiceButton({ onTranscript, className = '', size = 'md' }: VoiceButtonProps) {
  const { t } = useTranslation('common');
  const [state, setState] = useState<'idle' | 'listening' | 'processing'>('idle');
  const [interim, setInterim] = useState('');
  const [supported, setSupported] = useState(false);

  const voiceInputRef = useRef<VoiceInput | null>(null);
  const onTranscriptRef = useRef(onTranscript);
  onTranscriptRef.current = onTranscript;

  useEffect(() => {
    const vi = new VoiceInput({
      onTranscript: (text, isFinal) => {
        if (isFinal) {
          setInterim('');
          onTranscriptRef.current(text);
        } else {
          setInterim(text);
        }
      },
      onError: (err) => {
        console.error('Voice input error:', err);
      },
      onStateChange: (newState) => {
        setState(newState);
        if (newState !== 'listening') {
          setInterim('');
        }
      },
    });
    voiceInputRef.current = vi;
    setSupported(Boolean(vi.isSupported));

    return () => {
      vi.abort();
    };
  }, []);

  const toggleListen = () => {
    if (!voiceInputRef.current?.isSupported) return;
    if (state === 'idle') {
      voiceInputRef.current.start();
    } else {
      voiceInputRef.current.stop();
    }
  };

  if (!supported) {
    return (
      <button
        type="button"
        disabled
        title={t('voice.unsupported')}
        aria-label={t('voice.unsupported')}
        className={`min-h-[44px] min-w-[44px] flex items-center justify-center rounded-full bg-gray-200 text-gray-600 ${sizeClass(size)} ${className}`}
      >
        <span aria-hidden="true">🎤</span>
      </button>
    );
  }

  const baseStyle = 'min-h-[44px] min-w-[44px] flex items-center justify-center rounded-full transition-all focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2';

  let stateStyle = 'bg-gray-100 hover:bg-gray-200 text-gray-800 border border-ink/15';
  if (state === 'listening') {
    stateStyle = 'bg-red-600 hover:bg-red-700 text-white animate-pulse shadow-lg shadow-red-500/40';
  } else if (state === 'processing') {
    stateStyle = 'bg-blue-600 text-white opacity-80 cursor-wait';
  }

  return (
    <div className="relative inline-block shrink-0">
      <button
        type="button"
        onClick={toggleListen}
        className={`${baseStyle} ${stateStyle} ${sizeClass(size)} ${className}`}
        aria-label={state === 'listening' ? t('voice.stopListening') : t('voice.startListening')}
        aria-pressed={state === 'listening'}
      >
        <span aria-hidden="true">{state === 'processing' ? '⏳' : '🎤'}</span>
      </button>

      {state === 'listening' && interim && (
        <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 w-max max-w-xs bg-black/85 text-white text-xs p-2 rounded shadow-lg pointer-events-none z-50">
          {interim}
        </div>
      )}
    </div>
  );
}

function sizeClass(size: string) {
  if (size === 'lg') return 'w-14 h-14 text-xl';
  return 'w-11 h-11 text-base';
}
