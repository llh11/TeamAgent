import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import type { AmbientMode, CaseBundleData, DemoTabId, ResearchScene, SectionId, ThemeMode } from '@/types/site';

export interface ToastItem {
  id: number;
  message: string;
}

interface FoundationContextValue {
  theme: ThemeMode;
  setTheme: (next: ThemeMode) => void;
  toggleTheme: () => void;
  toggleDarkHour: () => void;
  isDarkHourFlash: boolean;
  ambientMode: AmbientMode;
  setAmbientMode: (mode: AmbientMode) => void;
  showGridOverlay: boolean;
  toggleGridOverlay: () => void;
  activeSection: SectionId;
  setActiveSection: (id: SectionId) => void;
  activeDemoTab: DemoTabId;
  setActiveDemoTab: (tab: DemoTabId) => void;
  apiBase: string;
  setApiBase: (url: string) => void;
  backendMode: 'live' | 'offline';
  setBackendMode: (mode: 'live' | 'offline') => void;
  liveCardBundles: Partial<Record<ResearchScene, CaseBundleData>>;
  setLiveCardBundle: (scene: ResearchScene, bundle: CaseBundleData) => void;
  toasts: ToastItem[];
  pushToast: (message: string) => void;
}

const FoundationContext = createContext<FoundationContextValue | null>(null);

const THEME_STORAGE_KEY = 'web-foundation-theme';
const API_BASE_STORAGE_KEY = 'uniagent-research-api-base';

function readInitialApiBase(): string {
  try {
    return window.localStorage.getItem(API_BASE_STORAGE_KEY) || '';
  } catch {
    return '';
  }
}

function readInitialTheme(): ThemeMode {
  try {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (
      saved === 'deep-space' ||
      saved === 'dark-hour' ||
      saved === 'editorial-light'
    ) {
      return saved;
    }
    if (saved === 'editorial-dark') {
      return 'deep-space';
    }
  } catch {
    // 忽略受限存储环境
  }
  return 'deep-space';
}

export function FoundationProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<ThemeMode>(readInitialTheme);
  const [isDarkHourFlash, setIsDarkHourFlash] = useState(false);
  const [ambientMode, setAmbientMode] = useState<AmbientMode>('flow-wave');
  const [showGridOverlay, setShowGridOverlay] = useState(false);
  const [activeSection, setActiveSection] = useState<SectionId>('hero');
  const [activeDemoTab, setActiveDemoTab] = useState<DemoTabId>('private');
  const [apiBase, setApiBaseState] = useState<string>(readInitialApiBase);
  const [backendMode, setBackendMode] = useState<'live' | 'offline'>('offline');
  const [liveCardBundles, setLiveCardBundles] = useState<
    Partial<Record<ResearchScene, CaseBundleData>>
  >({});
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // 忽略受限存储环境
    }
  }, [theme]);

  const pushToast = useCallback((message: string) => {
    const id = Date.now() + Math.floor(Math.random() * 1000);
    setToasts((prev) => [...prev.slice(-3), { id, message }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((item) => item.id !== id));
    }, 2600);
  }, []);

  const setTheme = useCallback((next: ThemeMode) => {
    const doc = document as Document & {
      startViewTransition?: (cb: () => void) => void;
    };
    const prefersReduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (typeof doc.startViewTransition === 'function' && !prefersReduced) {
      doc.startViewTransition(() => {
        document.documentElement.dataset.theme = next;
        setThemeState(next);
      });
      return;
    }
    setThemeState(next);
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme(theme === 'editorial-light' ? 'deep-space' : 'editorial-light');
  }, [theme, setTheme]);

  const toggleDarkHour = useCallback(() => {
    const next: ThemeMode = theme === 'dark-hour' ? 'deep-space' : 'dark-hour';
    if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      setIsDarkHourFlash(true);
      window.setTimeout(() => setIsDarkHourFlash(false), 460);
    }
    setTheme(next);
    pushToast(
      next === 'dark-hour'
        ? '00:00 DARK HOUR // 影时间超频主题已激活'
        : '12/19 SAT · AFTER SCHOOL // 已切回深海极蓝星轨',
    );
  }, [theme, setTheme, pushToast]);

  const toggleGridOverlay = useCallback(() => {
    setShowGridOverlay((prev) => !prev);
  }, []);

  const setApiBase = useCallback((url: string) => {
    const clean = url.trim().replace(/\/+$/, '');
    setApiBaseState(clean);
    try {
      window.localStorage.setItem(API_BASE_STORAGE_KEY, clean);
    } catch {
      // 忽略受限存储环境
    }
  }, []);

  const setLiveCardBundle = useCallback(
    (scene: ResearchScene, bundle: CaseBundleData) => {
      setLiveCardBundles((prev) => ({ ...prev, [scene]: bundle }));
    },
    [],
  );

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable)
      ) {
        return;
      }
      if (event.shiftKey && event.key.toLowerCase() === 'd') {
        event.preventDefault();
        toggleDarkHour();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [toggleDarkHour]);

  const value = useMemo<FoundationContextValue>(
    () => ({
      theme,
      setTheme,
      toggleTheme,
      toggleDarkHour,
      isDarkHourFlash,
      ambientMode,
      setAmbientMode,
      showGridOverlay,
      toggleGridOverlay,
      activeSection,
      setActiveSection,
      activeDemoTab,
      setActiveDemoTab,
      apiBase,
      setApiBase,
      backendMode,
      setBackendMode,
      liveCardBundles,
      setLiveCardBundle,
      toasts,
      pushToast,
    }),
    [
      theme,
      setTheme,
      toggleTheme,
      toggleDarkHour,
      isDarkHourFlash,
      ambientMode,
      showGridOverlay,
      toggleGridOverlay,
      activeSection,
      activeDemoTab,
      apiBase,
      setApiBase,
      backendMode,
      liveCardBundles,
      setLiveCardBundle,
      toasts,
      pushToast,
    ],
  );

  return (
    <FoundationContext.Provider value={value}>
      {children}
    </FoundationContext.Provider>
  );
}

export function useFoundation() {
  const ctx = useContext(FoundationContext);
  if (!ctx) {
    throw new Error('useFoundation 必须在 FoundationProvider 内部使用');
  }
  return ctx;
}
