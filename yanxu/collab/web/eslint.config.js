import js from '@eslint/js'
import tseslint from 'typescript-eslint'

export default [
  { ignores: ['v4/**', 'test-results/**', 'playwright-report/**'] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
]
