import { defineConfig } from 'vite'

export default defineConfig({
  build: {
    outDir: 'v4',
    lib: {
      entry: 'src/workspaces.ts',
      name: 'TeamAgentWorkspaceModule',
      formats: ['es'],
      fileName: () => 'workspaces.js',
    },
  },
})
