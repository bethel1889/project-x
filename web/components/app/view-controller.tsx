'use client';

import { useEffect, useState } from 'react';
import { useTheme } from 'next-themes';
import { AnimatePresence, motion } from 'motion/react';
import { useAgent, useSessionContext } from '@livekit/components-react';
import { AgentSessionView_01 } from '@/components/agents-ui/blocks/agent-session-view-01';
import { ClaimPanels } from '@/components/app/claim-panels';
import { WelcomeView } from '@/components/app/welcome-view';

const MotionWelcomeView = motion.create(WelcomeView);
const MotionSessionView = motion.create(AgentSessionView_01);

const VIEW_MOTION_PROPS = {
  variants: {
    visible: {
      opacity: 1,
    },
    hidden: {
      opacity: 0,
    },
  },
  initial: 'hidden',
  animate: 'visible',
  exit: 'hidden',
  transition: {
    duration: 0.3,
    ease: 'easeOut' as const,
  },
};

interface ViewControllerProps {
  isVideoInputSupported: boolean;
}

export function ViewController({ isVideoInputSupported }: ViewControllerProps) {
  const { isConnected, start } = useSessionContext();
  const agent = useAgent();
  const { resolvedTheme } = useTheme();
  const [calling, setCalling] = useState(false);

  // "Calling" state: one bright pulse before Project X speaks up unprompted.
  useEffect(() => {
    let timer = 0;
    const onCalling = () => {
      setCalling(true);
      window.clearTimeout(timer);
      timer = window.setTimeout(() => setCalling(false), 650);
    };
    window.addEventListener('projectx-calling', onCalling);
    return () => {
      window.removeEventListener('projectx-calling', onCalling);
      window.clearTimeout(timer);
    };
  }, []);

  return (
    <AnimatePresence mode="wait">
      {/* Welcome view */}
      {!isConnected && (
        <MotionWelcomeView
          key="welcome"
          {...VIEW_MOTION_PROPS}
          startButtonText="Start the call"
          onStartCall={() => {
            void start({
              tracks: {
                microphone: { enabled: true, publishOptions: { preConnectBuffer: true } },
                camera: { enabled: true },
              },
            }).catch((error: unknown) => {
              console.error('Could not start the call', error);
            });
          }}
        />
      )}
      {/* Session view */}
      {isConnected && (
        <motion.div
          key="session-view"
          {...VIEW_MOTION_PROPS}
          className="grid h-svh grid-rows-[minmax(0,1fr)_minmax(14rem,42vh)] lg:grid-cols-[minmax(0,1fr)_22rem] lg:grid-rows-1"
        >
          <MotionSessionView
            preConnectMessage={
              agent.isConnected
                ? 'Project X is listening. Hold up a late ticket.'
                : 'Connecting to Project X'
            }
            controls={{
              leave: true,
              microphone: true,
              chat: true,
              camera: isVideoInputSupported,
              screenShare: isVideoInputSupported,
            }}
            isPreConnectBufferEnabled={true}
            themeMode={resolvedTheme === 'dark' ? 'dark' : 'light'}
            className={calling ? 'px-calling min-h-0' : 'min-h-0'}
          />
          <ClaimPanels />
        </motion.div>
      )}
    </AnimatePresence>
  );
}
