export {};

declare global {
  interface Window {
    vsbDesktop?: Readonly<{
      apiBaseUrl: string;
      appVersion: string;
      isPackaged: boolean;
      isSafeMode: boolean;
      launchStartedAt: number;
      onDeepLink: (listener: (url: string) => void) => () => void;
      getSecureSession?: () => Promise<{ sessionId: string; server: string; database: string; environment?: "development" | "test" | "staging" | "production" | "unclassified"; contextGeneration?: number } | null>;
      setSecureSession?: (value: { sessionId: string; server: string; database: string; environment?: "development" | "test" | "staging" | "production" | "unclassified"; contextGeneration?: number } | null) => Promise<boolean>;
      getRuntimeStatus?: () => Promise<{
        status: "healthy" | "degraded" | "recovering" | "unavailable" | "unknown";
        safeMode: boolean;
        reason?: string;
        services?: Record<string, string>;
        memory?: { totalBytes: number; softLimitBytes: number; criticalLimitBytes: number };
        metrics?: { cpuPercent?: number };
        update?: Record<string, unknown>;
      }>;
      onRuntimeStatus?: (listener: (status: Record<string, unknown>) => void) => () => void;
      onResourcePressure?: (listener: (status: Record<string, unknown>) => void) => () => void;
      onShutdownReadyRequest?: (listener: () => boolean | void | Promise<boolean | void>) => () => void;
      restartNormally?: () => Promise<boolean>;
      restartSafeMode?: () => Promise<boolean>;
      checkForUpdates?: () => Promise<Record<string, unknown>>;
      installUpdate?: () => Promise<boolean>;
      openUpdateDownload?: () => Promise<boolean>;
      getUpdateStatus?: () => Promise<Record<string, unknown>>;
      onUpdateStatus?: (listener: (status: Record<string, unknown>) => void) => () => void;
      openLogs?: () => Promise<string>;
      clearCaches?: () => Promise<boolean>;
      createSupportBundle?: (includeCrashDumps?: boolean) => Promise<string>;
      previewSupportBundle?: (includeCrashDumps?: boolean) => Promise<{
        included: string[];
        excluded: string[];
        crashDumpsIncluded: boolean;
      }>;
    }>;
  }

  interface WindowEventMap {
    "vsb:location-change": Event;
  }
}
