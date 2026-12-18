'use client';

import { useEffect, useState } from 'react';
import { Track } from 'livekit-client';
import { useRoomContext } from '@livekit/components-react';
import { TripAlerts } from '@/components/app/trip-alerts';

type PxEvent = {
  id: string;
  type: string;
  name: string;
  sponsor?: string | null;
  label: string;
  data: Record<string, unknown>;
  status: string;
};

type WatchRow = {
  ticket_id: string;
  train?: string | null;
  route: string;
  departure: string;
  expected_delay_minutes: number;
  state: string;
  consent: boolean;
  done: boolean;
};

// Shared control states: 44px target, pointer, visible focus ring, 150ms colour change.
const CONTROL =
  'min-h-11 cursor-pointer rounded-md py-2 text-sm transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground active:translate-y-px';

function euros(cents: unknown): string {
  const value = typeof cents === 'number' ? cents : 0;
  return new Intl.NumberFormat('de-AT', { style: 'currency', currency: 'EUR' }).format(value / 100);
}

export function ClaimPanels() {
  const room = useRoomContext();
  const [events, setEvents] = useState<PxEvent[]>([]);
  const [note, setNote] = useState('');
  const [paymentNote, setPaymentNote] = useState('');

  useEffect(() => {
    const onEvent = async (reader: { readAll: () => Promise<string> }) => {
      const event = JSON.parse(await reader.readAll()) as PxEvent;
      setEvents((current) => [...current, event]);
    };
    room.registerTextStreamHandler('projectx.events', onEvent);
    return () => {
      room.unregisterTextStreamHandler('projectx.events');
    };
  }, [room]);

  const money = [...events]
    .reverse()
    .find((event) => event.type === 'money' && typeof event.data.amount_cents === 'number');
  const claim = [...events].reverse().find((event) => event.type === 'claim');
  const pack = (claim?.data.pack ?? null) as {
    copy?: string;
    link?: string;
    deadline?: string;
    evidence_deadline?: string | null;
    amount_cents?: number;
    rule_id?: string;
    source_url?: string;
  } | null;
  const amount = typeof money?.data.amount_cents === 'number' ? money.data.amount_cents : null;
  const likely = money?.label === 'Likely';
  const provisional = money?.label === 'Provisional';
  const watchEvent = [...events].reverse().find((event) => event.name === 'watches');
  const watches = (watchEvent?.data.watches ?? []) as WatchRow[];
  const logEvents = events.filter((event) => event.name !== 'watches');
  const delayEvent = [...events]
    .reverse()
    .find(
      (event) =>
        event.name === 'get_delay' &&
        event.status === 'done' &&
        event.data.delay_minutes !== undefined
    );
  const delaySource = delayEvent
    ? `${String(delayEvent.data.delay_minutes)} min delay. ${delayEvent.label}.`
    : null;

  async function chooseSeed(seed: number) {
    setNote(`Asking Project X to read seed ${seed}.`);
    await room.localParticipant.sendText(JSON.stringify({ seed }), { topic: 'projectx.control' });
  }

  async function sendControl(message: Record<string, unknown>, text: string) {
    if (text) setNote(text);
    await room.localParticipant.sendText(JSON.stringify(message), { topic: 'projectx.control' });
  }

  async function grabFrame(
    media: MediaStreamTrack
  ): Promise<HTMLVideoElement | ImageBitmap | null> {
    const Capture = (
      window as unknown as {
        ImageCapture?: new (track: MediaStreamTrack) => { grabFrame: () => Promise<ImageBitmap> };
      }
    ).ImageCapture;
    if (Capture) {
      try {
        return await new Capture(media).grabFrame();
      } catch {
        // Fall through to a video element when the camera rejects a still grab.
      }
    }
    const video = document.createElement('video');
    video.muted = true;
    video.playsInline = true;
    video.srcObject = new MediaStream([media]);
    await video.play();
    if (video.readyState < 2) {
      await new Promise((resolve) => {
        const timer = window.setTimeout(resolve, 700);
        video.onloadeddata = () => {
          window.clearTimeout(timer);
          resolve(null);
        };
      });
    }
    if (!video.videoWidth) {
      video.pause();
      video.srcObject = null;
      return null;
    }
    return video;
  }

  async function snapTicket() {
    const publication = room.localParticipant.getTrackPublication(Track.Source.Camera);
    const media = publication?.track?.mediaStreamTrack;
    if (!media) {
      setNote('Turn the camera on, then snap the ticket.');
      return;
    }
    const frame = await grabFrame(media);
    if (!frame) {
      setNote('The camera frame is not ready. Hold the ticket in view and try again.');
      return;
    }
    const width = frame instanceof HTMLVideoElement ? frame.videoWidth : frame.width;
    const height = frame instanceof HTMLVideoElement ? frame.videoHeight : frame.height;
    const canvas = document.createElement('canvas');
    canvas.width = width || 640;
    canvas.height = height || 480;
    canvas.getContext('2d')?.drawImage(frame, 0, 0);
    if (frame instanceof HTMLVideoElement) {
      frame.pause();
      frame.srcObject = null;
    } else {
      frame.close();
    }
    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, 'image/jpeg', 0.85)
    );
    if (!blob) {
      setNote('Could not grab a frame. Hold the ticket steady and try again.');
      return;
    }
    const file = new File([blob], 'ticket.jpg', { type: 'image/jpeg' });
    await room.localParticipant.sendFile(file, {
      topic: 'projectx.snapshot',
      mimeType: 'image/jpeg',
    });
    setNote('Photo sent. Project X is reading it.');
  }

  return (
    <aside className="bg-background flex h-full min-h-0 flex-col gap-6 overflow-y-auto border-t p-4 lg:border-t-0 lg:border-l">
      <p className="text-base leading-snug font-semibold text-balance">
        Other travel apps tell you what went wrong. We make it right.
      </p>
      <TripAlerts events={events} send={sendControl} />
      <button
        type="button"
        onClick={() => void snapTicket()}
        className={`bg-foreground text-background hover:bg-foreground/85 w-full ${CONTROL}`}
      >
        Snap ticket
      </button>
      <section aria-labelledby="demo-controls">
        <h2 id="demo-controls" className="text-sm font-semibold">
          Demo controls
        </h2>
        <div className="mt-2 flex flex-wrap gap-2">
          {[1, 2, 3, 4, 5, 6, 7].map((seed) => (
            <button
              key={seed}
              type="button"
              onClick={() => void chooseSeed(seed)}
              className={`border-border hover:bg-muted min-w-11 border px-2 ${CONTROL}`}
            >
              Seed {seed}
            </button>
          ))}
        </div>
        <div className="mt-2 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() =>
              void sendControl(
                { action: 'inject', minutes: 74 },
                'Demo: +74 minutes put on the watched train.'
              )
            }
            className={`border-border hover:bg-muted border px-3 ${CONTROL}`}
          >
            Inject +74 min
          </button>
          <button
            type="button"
            onClick={() =>
              void sendControl({ action: 'arrive' }, 'Demo: clock moved past arrival.')
            }
            className={`border-border hover:bg-muted border px-3 ${CONTROL}`}
          >
            Skip to arrival
          </button>
        </div>
        {note ? (
          <p className="mt-2 text-sm" role="status">
            {note}
          </p>
        ) : null}
      </section>

      <section>
        <h2 className="text-lg font-semibold">Watched trips</h2>
        {watches.length === 0 ? (
          <p className="text-muted-foreground text-sm">No trains watched yet.</p>
        ) : (
          <ul className="mt-2 flex flex-col gap-2">
            {watches.map((watch) => (
              <li key={watch.ticket_id} className="text-sm">
                <span className="font-medium">
                  {watch.train ?? 'Train'} {watch.route}
                </span>
                <span className="block">
                  Leaves {watch.departure}.{' '}
                  {watch.expected_delay_minutes > 0
                    ? `Expected ${watch.expected_delay_minutes} min late.`
                    : 'No delay reported.'}{' '}
                  {watch.done ? `Arrived: ${watch.state.replace(/_/g, ' ')}.` : 'Watching.'}
                  {watch.consent && !watch.done
                    ? ' Your yes is stored; the claim waits for the actual arrival.'
                    : ''}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h2 className="text-lg font-semibold">
          {provisional ? 'Provisional – final after arrival' : likely ? 'Likely owed' : 'Amount'}
        </h2>
        <p className="text-4xl font-semibold text-[var(--money)] tabular-nums">
          {amount === null ? '—' : euros(amount)}
        </p>
        {typeof money?.data.rule_id === 'string' ? (
          <p className="mt-2 text-sm">
            {money.data.rule_id}
            {typeof money.data.source_url === 'string' ? (
              <>
                {' '}
                <a className="underline" href={money.data.source_url}>
                  source
                </a>
              </>
            ) : null}
          </p>
        ) : (
          <p className="text-muted-foreground mt-2 text-sm">No decision yet.</p>
        )}
        {typeof money?.data.reason === 'string' ? (
          <p className="mt-2 text-sm">{money.data.reason}</p>
        ) : null}
        {delaySource ? <p className="text-muted-foreground mt-2 text-sm">{delaySource}</p> : null}
      </section>

      <section>
        <h2 className="text-lg font-semibold">Claim pack</h2>
        {pack?.copy ? (
          <>
            <pre className="mt-2 text-sm whitespace-pre-wrap">{pack.copy}</pre>
            {pack.link ? (
              <a className="mt-2 inline-block underline" href={pack.link}>
                Open the operator form
              </a>
            ) : null}
            <label className="mt-3 block text-sm" htmlFor="payment-note">
              Payment details, typed here only
            </label>
            <textarea
              id="payment-note"
              value={paymentNote}
              onChange={(event) => setPaymentNote(event.target.value)}
              className="border-border mt-1 min-h-16 w-full rounded-md border p-2 text-sm"
              autoComplete="off"
              placeholder="Stays in this browser. Not sent or saved."
            />
          </>
        ) : (
          <p className="text-muted-foreground text-sm">Prepared after a spoken yes.</p>
        )}
      </section>

      <section>
        <h2 className="text-lg font-semibold">Agent log</h2>
        <ol className="mt-2 flex flex-col gap-3">
          {logEvents.length === 0 ? (
            <li className="text-muted-foreground text-sm">Waiting for a tool.</li>
          ) : null}
          {logEvents.map((event) => (
            <li key={event.id} className="text-sm">
              {event.status === 'failed' ? (
                <span className="text-destructive font-medium">Failed: </span>
              ) : null}
              {event.status === 'running' ? <span className="font-medium">Checking: </span> : null}
              <span className="font-medium">{event.label}</span>
              {event.sponsor && !event.label.includes(event.sponsor) ? (
                <span> powered by {event.sponsor}</span>
              ) : null}
              {typeof event.data.summary === 'string' ? (
                <span className="block">{event.data.summary}</span>
              ) : null}
            </li>
          ))}
        </ol>
      </section>
    </aside>
  );
}
