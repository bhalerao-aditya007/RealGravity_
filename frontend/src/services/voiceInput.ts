export interface VoiceInputCallbacks {
  onTranscript: (text: string, isFinal: boolean) => void;
  onError: (error: string) => void;
  onStateChange: (state: 'idle' | 'listening' | 'processing') => void;
}

export class VoiceInput {
  private recognition: any = null;
  private callbacks: VoiceInputCallbacks;
  private _state: 'idle' | 'listening' | 'processing' = 'idle';
  private manualStop = false;

  constructor(callbacks: VoiceInputCallbacks) {
    this.callbacks = callbacks;
    const SpeechRecognition = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (SpeechRecognition) {
      this.recognition = new SpeechRecognition();
      this.recognition.continuous = true;
      this.recognition.interimResults = true;
      this.recognition.lang = 'en-US';

      this.recognition.onresult = (event: any) => {
        let finalTranscript = '';
        let interimTranscript = '';
        for (let i = event.resultIndex; i < event.results.length; ++i) {
          if (event.results[i].isFinal) {
            finalTranscript += event.results[i][0].transcript;
          } else {
            interimTranscript += event.results[i][0].transcript;
          }
        }
        if (finalTranscript) {
          this.callbacks.onTranscript(finalTranscript, true);
        } else if (interimTranscript) {
          this.callbacks.onTranscript(interimTranscript, false);
        }
      };

      this.recognition.onerror = (event: any) => {
        this.callbacks.onError(event.error);
        this.setState('idle');
      };

      this.recognition.onend = () => {
        if (!this.manualStop && this._state === 'listening') {
          try {
            this.recognition.start();
          } catch (e) {
            this.setState('idle');
          }
        } else if (this._state === 'listening') {
            this.setState('idle');
        }
      };
    }
  }

  get isSupported(): boolean {
    return !!this.recognition;
  }

  get state(): string {
    return this._state;
  }

  private setState(state: 'idle' | 'listening' | 'processing') {
    this._state = state;
    this.callbacks.onStateChange(state);
  }

  start(): void {
    if (!this.isSupported) return;
    this.manualStop = false;
    try {
      this.recognition.start();
      this.setState('listening');
    } catch (e) {
      // ignore
    }
  }

  stop(): void {
    if (!this.isSupported) return;
    this.manualStop = true;
    this.setState('processing');
    this.recognition.stop();
    setTimeout(() => {
        if (this._state === 'processing') this.setState('idle');
    }, 1000);
  }

  abort(): void {
    if (!this.isSupported) return;
    this.manualStop = true;
    this.recognition.abort();
    this.setState('idle');
  }
}
