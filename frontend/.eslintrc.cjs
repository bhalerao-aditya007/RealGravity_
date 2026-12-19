module.exports = {
  root: true,
  parser: '@typescript-eslint/parser',
  parserOptions: {
    ecmaVersion: 2022,
    sourceType: 'module',
    ecmaFeatures: { jsx: true },
  },
  plugins: ['i18next'],
  rules: {
    'i18next/no-literal-string': [
      'error',
      {
        mode: 'jsx-text-only',
        'jsx-attributes': {
          include: ['title', 'placeholder', 'alt', 'aria-label'],
        },
        words: {
          exclude: [
            '[0-9!-/:-@\\[-`{-~]+',
            'R',
            '3D',
            'PR',
            'CI',
            'DAG',
            'LLM',
            'PDF',
            'ZIP',
            'PY',
            'TS',
            'JS',
            'HTML',
            'CSS',
            'MD',
            'TXT',
            'JSON',
            'RealGravity',
            'English',
            'తెలుగు',
            'हिन्दी',
            'S{{stage}}',
            'Diya',
            'MOD',
            'OK',
          ],
        },
      },
    ],
  },
  overrides: [
    {
      files: ['src/tests/**', 'src/i18n/**', 'src/mock/**', '**/*.test.ts', '**/*.test.tsx', '**/*.stories.*'],
      rules: {
        'i18next/no-literal-string': 'off',
      },
    },
  ],
};
