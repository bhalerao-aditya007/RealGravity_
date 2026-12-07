import JSZip from 'jszip';
import { PRODUCT_NAME } from '@/config/env';

export interface ProjectFile {
  path: string;
  content: string;
  language: string;
}

/**
 * Legacy helper retained only as an empty-map stub so no fabricated
 * sample project can ever appear as real run deliverables.
 */
export function generateProjectFiles(_goal: string): Record<string, string> {
  return {};
}

export async function downloadProjectZip(goal: string, files: Record<string, string>) {
  const fileMap = files || {};
  const entries = Object.entries(fileMap);
  if (entries.length === 0) return;

  const zip = new JSZip();
  const folderName =
    goal.replace(/[^a-zA-Z0-9_-]/g, '-').toLowerCase().slice(0, 40) ||
    `${PRODUCT_NAME.toLowerCase()}-deliverables`;
  const root = zip.folder(folderName);

  for (const [filePath, content] of entries) {
    root?.file(filePath, content);
  }

  const blob = await zip.generateAsync({ type: 'blob' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${folderName}-source.zip`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export function downloadSingleFile(filename: string, content: string) {
  const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export function downloadMarkdownReport(goal: string, markdown: string) {
  const slug = goal.replace(/[^a-zA-Z0-9_-]/g, '-').toLowerCase().slice(0, 32) || PRODUCT_NAME.toLowerCase();
  downloadSingleFile(`${slug}-final-report.md`, markdown);
}
