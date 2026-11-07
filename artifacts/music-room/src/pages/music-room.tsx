import { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { getGetMusicRoomConfigQueryKey, useGetMusicRoomConfig } from '@workspace/api-client-react';
import { getInitData, initTelegram } from '@/lib/telegram';
import { Onboarding } from '@/components/onboarding';
import { Shell, StateScreen, Wordmark } from '@/components/brand';
import { Skeleton } from '@/components/ui/skeleton';
import { LiveRoom } from '@/pages/live-room';

function ConfigSkeleton() {
  return (
    <Shell>
      <div className="mx-auto max-w-5xl px-5 py-6" data-testid="status-loading">
        <Wordmark />
        <Skeleton className="mt-14 h-16 w-3/4" />
        <Skeleton className="mt-3 h-16 w-1/2" />
        <Skeleton className="mt-6 h-5 w-2/3" />
        <div className="mt-12 grid gap-5 md:grid-cols-2">
          <Skeleton className="h-52 rounded-[1.5rem]" />
          <Skeleton className="h-52 rounded-[1.5rem]" />
        </div>
      </div>
    </Shell>
  );
}

export default function MusicRoomPage() {
  const [initData, setInitData] = useState(() => getInitData());
  useEffect(() => {
    initTelegram();
    setInitData(getInitData());
  }, []);

  const config = useGetMusicRoomConfig({
    query: { queryKey: getGetMusicRoomConfigQueryKey(), refetchInterval: 15000 },
  });

  if (config.isLoading) return <ConfigSkeleton />;
  if (config.isError || !config.data)
    return (
      <StateScreen testId="state-config-error" tone="error" kicker="Server unreachable" title="The room server is not answering." body="We could not load Music Room status. It may be restarting.">
        <button onClick={() => config.refetch()} className="press ink-shadow inline-flex items-center gap-2 rounded-full border-2 border-foreground bg-primary px-5 py-3 font-semibold text-primary-foreground" data-testid="button-retry-config">
          <RefreshCw className={`h-4 w-4 ${config.isFetching ? 'animate-spin' : ''}`} /> Try again
        </button>
      </StateScreen>
    );

  const cfg = config.data;
  if (!initData || !cfg.configured) {
    return <Onboarding config={cfg} onRefresh={() => config.refetch()} refreshing={config.isFetching} />;
  }
  return <LiveRoom initData={initData} wsPath={cfg.websocket_path} />;
}
