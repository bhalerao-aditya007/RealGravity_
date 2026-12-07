const env = (k: string): string | undefined =>
  (import.meta as any).env?.[k] ??
  (typeof process !== 'undefined' ? process.env?.[k] : undefined);

export const PRODUCT_NAME = 'RealGravity';
export const API_URL = env('VITE_API_URL') ?? 'http://localhost:8000';
export const USE_MOCK = (env('VITE_USE_MOCK') ?? 'true') !== 'false';
export const BRIDGE_TOKEN = env('VITE_BRIDGE_TOKEN') ?? '';
