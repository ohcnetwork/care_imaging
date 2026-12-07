import {
  createContext,
  useContext,
  useMemo,
  useCallback,
  type ReactNode,
} from "react";
import {
  useQuery,
  useMutation,
  type UseMutationOptions,
} from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { request, imagingPath } from "./api/client";
import type { Config } from "./api/types";
import english from "./locale/en.json";

const EmptyAuth = createContext<{ user?: { id?: string } } | null>(null);
const ImagingContext = createContext<{ key: string[]; config?: Config }>({
  key: [],
});

export function ImagingProvider({
  children,
  compact = false,
}: {
  children: ReactNode;
  compact?: boolean;
}) {
  const auth = useContext(window.AuthUserContext ?? EmptyAuth);
  const key = [
    "care_imaging",
    window.CARE_API_URL ?? window.location.origin,
    auth?.user?.id ?? "staff",
  ];
  const config = useQuery({
    queryKey: [...key, "config"],
    queryFn: ({ signal }) =>
      request<Config>(imagingPath("config/"), { signal }),
    meta: { persist: false },
  });
  const { i18n } = useTranslation();
  useMemo(() => {
    if (!i18n.hasResourceBundle("en", "care_imaging_fe"))
      i18n.addResourceBundle("en", "care_imaging_fe", english, true, false);
  }, [i18n]);
  return (
    <ImagingContext.Provider
      value={{
        key: [
          ...key,
          config.data?.tenant.id ?? "unresolved",
          config.data?.archive.id ?? "unresolved",
        ],
        config: config.data,
      }}
    >
      {config.error ? (
        <div
          className={compact ? "text-sm text-destructive" : "ci-error"}
          role="alert"
        >
          {config.error.message}
        </div>
      ) : config.isLoading ? (
        <div
          className={compact ? "text-sm text-muted-foreground" : "ci-empty"}
          role="status"
        >
          {i18n.t(compact ? "Loading images…" : "Loading imaging workspace…", {
            ns: "care_imaging_fe",
          })}
        </div>
      ) : (
        children
      )}
    </ImagingContext.Provider>
  );
}

export function useImaging() {
  const context = useContext(ImagingContext);
  const { t } = useTranslation("care_imaging_fe", { keyPrefix: undefined });
  const translate = useCallback(
    (key: string, values?: Record<string, unknown>) =>
      t(key, {
        defaultValue: key,
        nsSeparator: false,
        keySeparator: false,
        ...values,
      }) as string,
    [t],
  );
  return {
    ...context,
    t: translate,
  };
}

export function useImagingQuery<T>(path: string, enabled = true) {
  const { key, config } = useImaging();
  return useQuery({
    queryKey: [...key, path],
    queryFn: ({ signal }) => request<T>(imagingPath(path), { signal }),
    enabled: enabled && !!config,
    meta: { persist: false },
    refetchOnWindowFocus: false,
  });
}

/** Scope the host's mutation cache as explicitly as the imaging query cache. */
export function useScopedImagingMutation<
  TData = unknown,
  TVariables = void,
  TContext = unknown,
>(options: UseMutationOptions<TData, Error, TVariables, TContext>) {
  const { key } = useImaging();
  return useMutation({
    ...options,
    mutationKey: [...key, ...(options.mutationKey ?? ["write"])],
  });
}
