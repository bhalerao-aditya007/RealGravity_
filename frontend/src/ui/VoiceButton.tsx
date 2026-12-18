import React, { useState, useEffect, useRef } from 'react';
import { VoiceInput } from '../services/voiceInput';

interface VoiceButtonProps {
  onTranscript: (text: string) => void;
  className?: string;
  size?: 'sm' | 'md' | 'lg';
}

export default function VoiceButton({ onTranscript, className = '', size = 'md' }: VoiceButtonProps) {
  const [state, setState] = useState<'idle' | 'listening' | 'processing'>('idle');
  const [interim, setInterim] = useState('');
  
  const voiceInputRef = useRef<VoiceInput | null>(null);
  const onTranscriptRef = useRef(onTranscript);
  onTranscriptRef.current = onTranscript;

  useEffect(() => {
    voiceInputRef.current = new VoiceInput({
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
      }
    });

    return () => {
      voiceInputRef.current?.abort();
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

  if (!voiceInputRef.current?.isSupported) {
    return (
      <button disabled title="Voice not supported in this browser" className={`rounded-full bg-gray-300 ${sizeClass(size)} ${className}`}>
        🎤
      </button>
    );
  }

  const baseStyle = "flex items-center justify-center rounded-full transition-all focus:outline-none focus:ring-2 focus:ring-offset-2";
  
  let stateStyle = "bg-gray-100 hover:bg-gray-200 text-gray-700";
  if (state === 'listening') {
    stateStyle = "bg-red-500 hover:bg-red-600 text-white animate-pulse shadow-lg shadow-red-500/50";
  } else if (state === 'processing') {
    stateStyle = "bg-blue-500 text-white opacity-75 cursor-wait";
  }

  return (
    <div className="relative inline-block">
      <button 
        onClick={toggleListen}
        className={`${baseStyle} ${stateStyle} ${sizeClass(size)} ${className}`}
        aria-label={state === 'listening' ? "Stop listening" : "Start listening"}
      >
        {state === 'processing' ? '⏳' : '🎤'}
      </button>
      
      {state === 'listening' && interim && (
        <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 w-max max-w-xs bg-black/80 text-white text-xs p-2 rounded shadow-lg pointer-events-none z-50">
          {interim}
        </div>
      )}
    </div>
  );
}

function sizeClass(size: string) {
  if (size === 'sm') return 'w-8 h-8 text-sm';
  if (size === 'lg') return 'w-14 h-14 text-xl';
  return 'w-10 h-10 text-base';
}
