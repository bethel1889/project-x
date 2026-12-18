'use client';

import { useState } from 'react';
import { CONTROL_CHANNEL } from '@/components/app/trip-alerts';

const CONTROL =
  'min-h-11 w-full cursor-pointer rounded-md border px-3 py-2 text-base transition-colors duration-150 hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground';

/** Demo control tab: drives the call tab through a BroadcastChannel, even while that tab is hidden. */
export default function ControlPage() {
  const [sent, setSent] = useState('');

  function post(message: Record<string, unknown>, label: string) {
    const channel = new BroadcastChannel(CONTROL_CHANNEL);
    channel.postMessage(message);
    channel.close();
    setSent(`Sent: ${label}`);
  }

  return (
    <main className="mx-auto flex max-w-sm flex-col gap-3 p-6">
      <h1 className="text-2xl font-semibold">Project X demo controls</h1>
      <p className="text-muted-foreground text-sm">
        Keep the call open in another tab of this browser. These buttons reach it even when it is
        hidden.
      </p>
      <button type="button" className={CONTROL} onClick={() => post({ seed: 7 }, 'add seed 7')}>
        Add seed 7 (RJX 166)
      </button>
      <button
        type="button"
        className={CONTROL}
        onClick={() => post({ action: 'inject', minutes: 74 }, 'inject +74 min')}
      >
        Inject +74 min
      </button>
      <button
        type="button"
        className={CONTROL}
        onClick={() => post({ action: 'arrive' }, 'skip to arrival')}
      >
        Skip to arrival
      </button>
      <p role="status" className="text-sm">
        {sent}
      </p>
    </main>
  );
}
