import React from 'react';
import { useApp } from './context/AppContext';
import AppHeader from './components/AppHeader';
import BottomNavBar from './components/BottomNavBar';
import AskCounselScreen from './screens/AskCounselScreen';
import MatchAgentScreen from './screens/MatchAgentScreen';
import UpcomingMatchesScreen from './screens/UpcomingMatchesScreen';
import ProUpgradeScreen from './screens/ProUpgradeScreen';
import SignInScreen from './screens/SignInScreen';

export default function App() {
  const { currentScreen } = useApp();

  const renderActiveScreen = () => {
    switch (currentScreen) {
      case 'ask':
        return <AskCounselScreen />;
      case 'match':
        return <MatchAgentScreen />;
      case 'pro':
        return <ProUpgradeScreen />;
      case 'signin':
        return <SignInScreen />;
      case 'matches':
      default:
        return <UpcomingMatchesScreen />;
    }
  };

  return (
    <div className="flex flex-col h-screen w-full overflow-hidden bg-canvas text-ink font-sans transition-colors duration-300">
      {/* Top bar with brand, navigation and theme button */}
      <AppHeader />

      {/* Active screen; each screen scrolls on its own. The key replays the entrance animation. */}
      <main key={currentScreen} className="flex-1 flex flex-col min-h-0 overflow-hidden">
        {renderActiveScreen()}
      </main>

      {/* Phone navigation */}
      <BottomNavBar />
    </div>
  );
}
