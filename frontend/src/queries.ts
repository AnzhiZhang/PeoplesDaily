import { QueryCache, QueryClient, queryOptions } from "@tanstack/react-query";
import { api, ApiError } from "./api";

export const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: (error) => {
      if (error instanceof ApiError && error.status === 401) {
        void clearSession();
      }
    },
  }),
  defaultOptions: {
    queries: {
      staleTime: 60_000,
      gcTime: 30 * 60_000,
      retry: false,
    },
  },
});

export function apiQuery<T>(path: string) {
  return queryOptions({
    queryKey: path.split("?"),
    queryFn: ({ signal }) => api<T>(path, { signal }),
  });
}

export async function clearSession() {
  await queryClient.cancelQueries();
  queryClient.clear();
  queryClient.setQueryData(["/me"], null);
}
