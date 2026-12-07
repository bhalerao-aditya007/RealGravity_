export class VoiceTTS {
  private apiKey: string | null;
  private voiceId: string;
  private audioContext: AudioContext | null = null;
  private audioBufferSource: AudioBufferSourceNode | null = null;

  constructor() {
    this.apiKey = import.meta.env.VITE_ELEVENLABS_API_KEY || null;
    this.voiceId = import.meta.env.VITE_ELEVENLABS_VOICE_ID || 'EXAVITQu4vr4xnSDxMaL';
  }

  get isAvailable(): boolean {
    return !!this.apiKey || ('speechSynthesis' in window);
  }

  async speak(text: string): Promise<void> {
    this.stop();

    if (this.apiKey) {
      try {
        const response = await fetch(`https://api.elevenlabs.io/v1/text-to-speech/${this.voiceId}/stream`, {
          method: 'POST',
          headers: {
            'Accept': 'audio/mpeg',
            'xi-api-key': this.apiKey,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            text,
            model_id: 'eleven_monolingual_v1',
            voice_settings: {
              stability: 0.5,
              similarity_boost: 0.5
            }
          })
        });

        if (!response.ok) throw new Error('ElevenLabs TTS failed');

        const arrayBuffer = await response.arrayBuffer();
        if (!this.audioContext) {
            this.audioContext = new (window.AudioContext || (window as any).webkitAudioContext)();
        }
        const audioBuffer = await this.audioContext.decodeAudioData(arrayBuffer);
        this.audioBufferSource = this.audioContext.createBufferSource();
        this.audioBufferSource.buffer = audioBuffer;
        this.audioBufferSource.connect(this.audioContext.destination);
        this.audioBufferSource.start(0);
        return;
      } catch (err) {
        console.error('TTS error falling back to browser', err);
      }
    }

    if ('speechSynthesis' in window) {
      const utterance = new SpeechSynthesisUtterance(text);
      window.speechSynthesis.speak(utterance);
    }
  }

  stop(): void {
    if (this.audioBufferSource) {
      this.audioBufferSource.stop();
      this.audioBufferSource = null;
    }
    if ('speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
  }
}
