export type RiskLevel = 'low' | 'medium' | 'high' | 'critical';

export interface RiskAssessment {
  level: RiskLevel;
  reasoning: string;
  factors: string[];
}

export function extractBaseCommand(command: string): string {
  if (!command) return '';
  const match = command.trim().match(/^([^\s]+)/);
  return match ? match[1] : '';
}

export function isPathOutsideProject(path: string, projectRoot?: string): boolean {
  if (!path) return false;
  
  if (path.startsWith('/') || /^[a-zA-Z]:/.test(path) || path.startsWith('\\')) {
    return true;
  }
  
  const parts = path.split(/[/\\]/);
  let depth = 0;
  for (const part of parts) {
    if (part === '..') {
      depth--;
      if (depth < 0) return true;
    } else if (part !== '.' && part !== '') {
      depth++;
    }
  }
  return false;
}

export function isSensitivePath(path: string): boolean {
  if (!path) return false;
  const lowerPath = path.toLowerCase();
  
  if (lowerPath.includes('/.ssh/') || lowerPath.includes('\\.ssh\\')) return true;
  if (lowerPath.includes('id_rsa')) return true;
  if (lowerPath.endsWith('.pem') || lowerPath.endsWith('.key')) return true;
  if (lowerPath.includes('credential') || lowerPath.includes('secret')) return true;
  if (lowerPath.includes('/etc/shadow') || lowerPath.includes('/etc/passwd')) return true;
  if (lowerPath.includes('.env') || lowerPath.includes('api_key')) return true;
  
  return false;
}

export function classifyRisk(action: string, resource: string, preview?: string): RiskAssessment {
  const factors: string[] = [];
  
  if (action === 'read' || action === 'edit' || action === 'write') {
    if (isSensitivePath(resource)) {
      factors.push(`Sensitive file access: ${resource}`);
      return { level: 'critical', reasoning: 'Accessing sensitive credentials or keys', factors };
    }
    if (isPathOutsideProject(resource)) {
      factors.push(`Path outside project: ${resource}`);
      return { level: 'high', reasoning: 'Accessing files outside the project directory', factors };
    }
    
    if (action === 'edit' || action === 'write') {
      if (resource.endsWith('package.json') || resource.endsWith('.gitignore') || resource.endsWith('tsconfig.json')) {
        factors.push(`Config file modification: ${resource}`);
        return { level: 'medium', reasoning: 'Modifying project configuration', factors };
      }
      factors.push('File write');
      return { level: 'medium', reasoning: 'Writing to a file', factors };
    }
    
    factors.push('File read');
    return { level: 'low', reasoning: 'Reading a file within project', factors };
  }

  const cmd = resource.trim();
  const lowerCmd = cmd.toLowerCase();
  
  if (/\brm\b\s+-r?f\b/.test(cmd) || /\brm\b\s+-fr\b/.test(cmd)) {
    factors.push('recursive forced deletion');
    return { level: 'critical', reasoning: 'Destructive file removal', factors };
  }
  if (/\bgit\b\s+push\b.*(--force|-f)\b/.test(cmd)) {
    factors.push('force push');
    return { level: 'critical', reasoning: 'Destructive git push', factors };
  }
  if (/\b(DROP TABLE|DROP DATABASE|TRUNCATE)\b/i.test(cmd)) {
    factors.push('SQL destruction');
    return { level: 'critical', reasoning: 'Destructive database operation', factors };
  }
  if (/\bsudo\b/.test(cmd)) {
    factors.push('privilege escalation');
    return { level: 'critical', reasoning: 'Running commands with superuser privileges', factors };
  }
  if (/\bchmod\b\s+777\b/.test(cmd)) {
    factors.push('dangerous permissions');
    return { level: 'critical', reasoning: 'Making files world-writable', factors };
  }
  if (/\b(curl|wget)\b.*\|\s*(sh|bash)/.test(cmd)) {
    factors.push('remote code execution');
    return { level: 'critical', reasoning: 'Piping remote content to a shell', factors };
  }
  
  const args = cmd.split(/\s+/).slice(1);
  for (const arg of args) {
    if (!arg.startsWith('-')) {
      if (isSensitivePath(arg)) {
        if (arg.includes('/etc/shadow') || arg.includes('/etc/passwd')) {
            factors.push('sensitive system file');
        } else {
            factors.push('credential file read');
        }
        return { level: 'critical', reasoning: 'Command accesses sensitive file', factors };
      }
      if (isPathOutsideProject(arg)) {
        factors.push(`Path outside project`);
      }
    }
  }

  if (factors.some(f => f.startsWith('Path outside project'))) {
    return { level: 'high', reasoning: 'Command accesses files outside project', factors };
  }
  if (/\b(npm|pip|cargo|apt|brew)\b\s+install\b/.test(cmd)) {
    factors.push('package installation');
    return { level: 'high', reasoning: 'Installing new packages', factors };
  }
  if (/\bgit\b\s+push\b/.test(cmd)) {
    factors.push('push to remote');
    return { level: 'high', reasoning: 'Pushing code to remote repository', factors };
  }
  if (/^\b(ssh|scp)\b/.test(cmd)) {
    factors.push('remote access');
    return { level: 'high', reasoning: 'Remote access command', factors };
  }
  if (/\bgit\b\s+reset\b\s+--hard\b/.test(cmd)) {
    factors.push('destructive reset');
    return { level: 'high', reasoning: 'Hard reset discards working tree changes', factors };
  }
  if (/^\b(curl|wget|nc|netcat)\b/.test(cmd)) {
    factors.push('network access');
    return { level: 'high', reasoning: 'Network access command', factors };
  }
  if (/^\bdocker\b\s+(run|exec)\b/.test(cmd)) {
    factors.push('container operations');
    return { level: 'high', reasoning: 'Running docker containers', factors };
  }
  if (/^\b(rm|del|Remove-Item)\b/.test(cmd)) {
    factors.push('file deletion');
    return { level: 'high', reasoning: 'Deleting files', factors };
  }

  const baseCmd = extractBaseCommand(cmd);
  
  if (baseCmd === 'git') {
    if (/^\bgit\b\s+checkout\b/.test(cmd)) {
      factors.push('could discard changes');
      return { level: 'medium', reasoning: 'Git checkout could discard uncommitted changes', factors };
    }
    if (/^\bgit\b\s+stash\b\s+drop\b/.test(cmd)) {
      factors.push('loses stashed work');
      return { level: 'medium', reasoning: 'Dropping git stash', factors };
    }
    if (/^\bgit\b\s+(status|diff|log|branch)\b/.test(cmd)) {
      factors.push('read-only git');
      return { level: 'low', reasoning: 'Read-only git operation', factors };
    }
  }

  if (baseCmd === 'npm' && cmd.includes('run')) {
    if (/^\bnpm\b\s+run\b\s+lint\b/.test(cmd)) {
      factors.push('linter');
      return { level: 'low', reasoning: 'Running linter', factors };
    }
    factors.push('unknown scripts');
    return { level: 'medium', reasoning: 'Running npm script', factors };
  }

  if (baseCmd === 'node' || baseCmd.startsWith('python')) {
    factors.push('unknown script execution');
    return { level: 'medium', reasoning: 'Running script', factors };
  }

  const lowCmds = ['ls', 'dir', 'cat', 'head', 'tail', 'less', 'more', 'grep', 'rg', 'find', 'fd', 'echo', 'printf', 'date', 'whoami', 'pwd', 'which', 'where', 'type'];
  if (lowCmds.includes(baseCmd)) {
    if (baseCmd === 'cat' || baseCmd === 'head' || baseCmd === 'tail' || baseCmd === 'less' || baseCmd === 'more') {
      factors.push('file read');
      return { level: 'low', reasoning: 'Reading file contents', factors };
    }
    if (baseCmd === 'ls' || baseCmd === 'dir') {
      factors.push('read-only listing');
      return { level: 'low', reasoning: 'Listing directory contents', factors };
    }
    if (['grep', 'rg', 'find', 'fd'].includes(baseCmd)) {
      factors.push('search');
      return { level: 'low', reasoning: 'Searching files', factors };
    }
    factors.push('info command');
    return { level: 'low', reasoning: 'Information command', factors };
  }

  const testCmds = ['pytest', 'vitest', 'jest'];
  if (testCmds.includes(baseCmd) || (baseCmd === 'npm' && args[0] === 'test') || (baseCmd === 'cargo' && args[0] === 'test')) {
    factors.push('test runner');
    return { level: 'low', reasoning: 'Running tests', factors };
  }

  if (['eslint', 'prettier'].includes(baseCmd)) {
    factors.push('linter');
    return { level: 'low', reasoning: 'Running linter', factors };
  }

  factors.push('unknown command');
  return { level: 'medium', reasoning: 'Unknown or unparseable command', factors };
}
