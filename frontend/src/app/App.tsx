import { Suspense, lazy, useEffect, useState, type ComponentType } from "react";
import { createBrowserRouter, Outlet, RouterProvider, useNavigation, type RouteObject } from "react-router";
import { IsRestoringProvider, QueryClient, QueryClientProvider, useIsFetching, useIsMutating } from "@tanstack/react-query";
import { ToastProvider } from "./toasts";
import { ActiveContextProvider } from "./context";
import { Shell } from "./Shell";
import { PageHistory } from "./PageHistory";
import { pages } from "./routePatterns";
import { Skeleton } from "@/components/states";
import { NotFound } from "./NotFound";
import { PageError, PageLoadError } from "./PageError";
import { ApiError } from "@/api/errors";
import { useCrossTabSync } from "@/api/sync";
import { setPageTitle } from "./title";
import { LiveTitle } from "./LiveTitle";
import { CommandPalette } from "./CommandPalette";
import { OfflineSync } from "./OfflineSync";
import { MediaDraftNotice } from "./MediaDraftNotice";
import { UnsentStops } from "./UnsentStops";
import { MAX_AGE, useSavedQueries } from "./persist";
import { savedDataCache, useWarmSavedData } from "./savedData";

function makeQueryClient() {
  return new QueryClient({
    queryCache: savedDataCache(),
    defaultOptions: {
      queries: {
        /* Revisiting a page shows the last data instantly and refreshes
           behind it; 30 s keeps tab-switching from refetching everything. */
        staleTime: 30_000,
        /* As long as the saved copy lives (persist.ts), or it would be
           collected before it could be saved. */
        gcTime: MAX_AGE,
        retry: (count, error) => {
          if (error instanceof ApiError && error.status >= 400 && error.status < 500) return false;
          return count < 2;
        },
      },
    },
  });
}

function ProgressBar() {
  const navigation = useNavigation();
  const fetching = useIsFetching();
  const mutating = useIsMutating();
  if (navigation.state === "idle" && !mutating && !fetching) return null;
  return <div className="route-progress" aria-hidden="true" />;
}

function WarmSavedData() {
  useWarmSavedData();
  return null;
}

function Layout() {
  useCrossTabSync();
  return (
    <ActiveContextProvider>
      <WarmSavedData />
      <ProgressBar />
      <LiveTitle />
      <CommandPalette />
      <OfflineSync />
      <PageHistory>
        <Shell>
          <UnsentStops />
          <MediaDraftNotice />
          <Suspense fallback={<Skeleton lines={5} />}>
            <Outlet />
          </Suspense>
        </Shell>
      </PageHistory>
    </ActiveContextProvider>
  );
}

function titled(Component: ComponentType, title: string) {
  return function TitledPage() {
    useEffect(() => setPageTitle(title), []);
    return <Component />;
  };
}

export function buildRoutes(): RouteObject[] {
  return [
    {
      element: <Layout />,
      errorElement: <PageError />,
      children: [
        ...pages.map((page) => {
          const Page = lazy(() =>
            page.load().catch((cause: unknown) => {
              throw new PageLoadError(`Couldn't load ${page.title}`, { cause });
            }),
          );
          const Titled = titled(Page, page.title);
          /* Its own error element, so the shell and its navigation stay. */
          return { path: page.path, element: <Titled />, errorElement: <PageError /> };
        }),
        { path: "*", element: <NotFound /> },
      ],
    },
  ];
}

export function App({ queryClient: provided }: { queryClient?: QueryClient }) {
  const [queryClient] = useState(() => provided ?? makeQueryClient());
  const [router] = useState(() => createBrowserRouter(buildRoutes()));
  /* Tests pass their own client and skip the device cache. */
  const restoring = useSavedQueries(queryClient, !provided);
  return (
    <QueryClientProvider client={queryClient}>
      <IsRestoringProvider value={restoring}>
        <ToastProvider>
          <RouterProvider router={router} />
        </ToastProvider>
      </IsRestoringProvider>
    </QueryClientProvider>
  );
}
