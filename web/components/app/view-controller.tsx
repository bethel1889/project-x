'use client';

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
    duration: 0.5,
    ease: 'linear',
  },
};

interface ViewControllerProps {
  isVideoInputSupported: boolean;
}

export function ViewController({ isVideoInputSupported }: ViewControllerProps) {
  const { isConnected, start } = useSessionContext();
  const agent = useAgent();
  const { resolvedTheme } = useTheme();

  return (
    <AnimatePresence mode="wait">
      {/* Welcome view */}
      {!isConnected && (
        <MotionWelcomeView
          key="welcome"
          {...VIEW_MOTION_PROPS}
          startButtonText="Start call"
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
              agent.isConnected ? 'Agent is listening, ask it a question' : 'Waiting for agent'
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
            className="min-h-0"
          />
          <ClaimPanels />
        </motion.div>
      )}
    </AnimatePresence>
  );
}
