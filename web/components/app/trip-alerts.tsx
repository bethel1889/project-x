'use client';

import { useEffect, useRef, useState } from 'react';

type PxEvent = {
  id: string;
  type: string;
  name: string;
  label: string;
  data: Record<string, unknown>;
  status: string;
};

type Option = { choice: string; summary: string; coverage: string; source_label?: string };

type Send = (message: Record<string, unknown>, note: string) => Promise<void>;

export const CONTROL_CHANNEL = 'projectx-control';

const CONTROL =
  'min-h-11 cursor-pointer rounded-md border px-3 py-2 text-sm transition-colors duration-150 hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground active:translate-y-px';

function latest(events: PxEvent[], name: string): PxEvent | undefined {
  return [...events].reverse().find((event) => event.name === name);
}

/** One short soft chime, played once per alert (Web Audio, no file). */
function chime() {
  try {
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    const context = new AudioCtx();
    const tone = context.createOscillator();
    const gain = context.createGain();
    tone.frequency.value = 660;
    gain.gain.setValueAtTime(0.0001, context.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.08, context.currentTime + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, context.currentTime + 0.35);
    tone.connect(gain).connect(context.destination);
    tone.start();
    tone.stop(context.currentTime + 0.4);
  } catch {
    // Audio may be blocked until the page was used; the notification and title still show.
  }
}

export function TripAlerts({ events, send }: { events: PxEvent[]; send: Send }) {
  const [alertsAnswered, setAlertsAnswered] = useState(false);
  const [confirmRefund, setConfirmRefund] = useState(false);
  const notified = useRef(new Set<string>());
  const sendRef = useRef(send);
  sendRef.current = send;

  // Tell the agent whether anyone can hear it (Page Visibility API).
  useEffect(() => {
    const report = () =>
      void sendRef.current({ visible: document.visibilityState === 'visible' }, '');
    report();
    document.addEventListener('visibilitychange', report);
    return () => document.removeEventListener('visibilitychange', report);
  }, []);

  // Demo controls from a second tab (/control) or keyboard shortcuts; works while this tab is hidden.
  useEffect(() => {
    const channel = new BroadcastChannel(CONTROL_CHANNEL);
    channel.onmessage = (message: MessageEvent<Record<string, unknown>>) =>
      void sendRef.current(message.data, 'Demo control received from the control tab.');
    const onKey = (event: KeyboardEvent) => {
      if (!event.altKey || !event.shiftKey) return;
      if (event.key.toLowerCase() === 'i')
        void sendRef.current({ action: 'inject', minutes: 74 }, 'Demo: +74 minutes.');
      if (event.key.toLowerCase() === 'a')
        void sendRef.current({ action: 'arrive' }, 'Demo: skip to arrival.');
    };
    window.addEventListener('keydown', onKey);
    return () => {
      channel.close();
      window.removeEventListener('keydown', onKey);
    };
  }, []);

  const rescue = latest(events, 'rescue_alert');
  const choice = latest(events, 'choose_option');
  const claim = [...events].reverse().find((event) => event.type === 'claim' && event.data.pack);
  const askAlerts = latest(events, 'ask_alerts') ?? latest(events, 'answer_alerts');
  const openAlert = rescue && (!choice || events.indexOf(choice) < events.indexOf(rescue));

  // Hidden page: one browser notification, a flashing tab title and one chime per alert.
  useEffect(() => {
    if (!rescue || !rescue.data.notify || notified.current.has(rescue.id)) return;
    notified.current.add(rescue.id);
    const title = String(rescue.data.title);
    const body = String(rescue.data.body);
    if ('Notification' in window && Notification.permission === 'granted') {
      const shown = new Notification(title, { body, tag: rescue.id });
      shown.onclick = () => {
        window.focus();
        shown.close();
      };
    }
    chime();
    const original = document.title;
    let on = false;
    const timer = window.setInterval(() => {
      on = !on;
      document.title = on ? 'Project X: train delayed' : original;
      if (document.visibilityState === 'visible') {
        window.clearInterval(timer);
        document.title = original;
      }
    }, 1000);
    return () => {
      window.clearInterval(timer);
      document.title = original;
    };
  }, [rescue]);

  // The agent says it is calling: one bright pulse on the voice view.
  const calling = latest(events, 'calling');
  useEffect(() => {
    if (calling) window.dispatchEvent(new CustomEvent('projectx-calling'));
  }, [calling]);

  async function allowAlerts() {
    setAlertsAnswered(true);
    if (!('Notification' in window)) {
      await send(
        { alerts: 'unsupported' },
        'This browser cannot show alerts; Project X will alert you here.'
      );
      return;
    }
    const answer = await Notification.requestPermission();
    await send(
      { alerts: answer === 'granted' ? 'granted' : 'denied' },
      answer === 'granted' ? 'Alerts allowed.' : 'Alerts blocked; Project X will alert you here.'
    );
  }

  const options = (rescue?.data.options ?? []) as Option[];
  const stayOn = rescue?.data.stay_on as { label?: string } | undefined;

  return (
    <>
      <section aria-labelledby="mode-heading">
        <h2 id="mode-heading" className="sr-only">
          What do you want to do?
        </h2>
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            className={CONTROL}
            onClick={() => void send({ mode: 'claims' }, 'Find claims.')}
          >
            Find claims
          </button>
          <button
            type="button"
            className={CONTROL}
            onClick={() => void send({ mode: 'track' }, 'Track my trip.')}
          >
            Track my trip
          </button>
        </div>
      </section>

      {askAlerts && !alertsAnswered ? (
        <section aria-live="polite">
          <p className="text-sm">{String(askAlerts.data.summary)}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <button
              type="button"
              className={`bg-foreground text-background ${CONTROL}`}
              onClick={() => void allowAlerts()}
            >
              Allow alerts
            </button>
            <button
              type="button"
              className={CONTROL}
              onClick={() => {
                setAlertsAnswered(true);
                void send({ alerts: 'declined' }, 'Alerts stay in the app only.');
              }}
            >
              In the app only
            </button>
          </div>
        </section>
      ) : null}

      {openAlert ? (
        <section aria-live="assertive" className="bg-muted rounded-md p-3">
          <h2 className="text-base font-semibold">{String(rescue.data.title)}</h2>
          <p className="mt-1 text-sm">{String(rescue.data.body).replace(' Tap to talk.', '')}</p>
          <ul className="mt-2 flex flex-col gap-2 text-sm">
            {options.map((option) => (
              <li key={option.choice}>
                Switch: {option.summary}. {option.coverage}{' '}
                <span className="text-muted-foreground">{option.source_label}</span>
              </li>
            ))}
            {stayOn?.label ? <li>{stayOn.label}.</li> : null}
          </ul>
          <div className="mt-3 flex flex-wrap gap-2">
            {options.map((option, index) => (
              <button
                key={option.choice}
                type="button"
                className={CONTROL}
                onClick={() =>
                  void send({ choice: option.choice }, 'Switch noted. Nothing is booked.')
                }
              >
                Switch{options.length > 1 ? ` ${index + 1}` : ''}
              </button>
            ))}
            <button
              type="button"
              className={CONTROL}
              onClick={() => void send({ choice: 'stay' }, 'Staying on.')}
            >
              Stay on
            </button>
            <button type="button" className={CONTROL} onClick={() => setConfirmRefund(true)}>
              Refund instead
            </button>
          </div>
          {confirmRefund ? (
            <div className="mt-2 text-sm" role="alert">
              A refunded trip gets no delay compensation.{' '}
              <button
                type="button"
                className={CONTROL}
                onClick={() => {
                  setConfirmRefund(false);
                  void send({ choice: 'refund', confirmed: true }, 'Refund chosen.');
                }}
              >
                Refund anyway
              </button>
            </div>
          ) : null}
        </section>
      ) : null}

      {claim ? (
        <section>
          <h2 className="text-sm font-semibold">Payout</h2>
          <div className="mt-2 flex flex-wrap gap-2">
            <button
              type="button"
              className={CONTROL}
              onClick={() => void send({ payout: 'bank' }, 'Paid as money.')}
            >
              Bank
            </button>
            <button
              type="button"
              className={CONTROL}
              onClick={() => void send({ payout: 'voucher' }, 'Voucher.')}
            >
              Voucher
            </button>
          </div>
        </section>
      ) : null}
    </>
  );
}
