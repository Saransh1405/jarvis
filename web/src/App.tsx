import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes, useSearchParams } from "react-router-dom";
import Shell from "./components/Shell";
import { useAuth } from "./lib/auth";
import Apps from "./pages/Apps";
import Chat from "./pages/Chat";
import AppCallback from "./pages/AppCallback";
import GoogleCallback from "./pages/GoogleCallback";
import Home from "./pages/Home";
import Landing from "./pages/Landing";
import Findings from "./pages/Findings";
import Memory from "./pages/Memory";
import Models from "./pages/Models";
import Plans from "./pages/Plans";
import Settings from "./pages/Settings";
import SignIn from "./pages/SignIn";
import BotPage from "./pages/Bot";
import Bots from "./pages/Bots";
import Computer from "./pages/Computer";
import Files from "./pages/Files";
import Skills from "./pages/Skills";
import TaskDetail from "./pages/TaskDetail";
import Tasks from "./pages/Tasks";
import NewBot from "./pages/NewBot";
import Teach from "./pages/Teach";
import Team from "./pages/Team";
import Trips from "./pages/Trips";
import { PreviewProvider } from "./lib/preview";
import { Loading } from "./components/ui";

const Usage = lazy(() => import("./pages/Usage"));

function Private({ children }: { children: ReactNode }) {
  const { signedIn } = useAuth();
  return signedIn ? children : <Navigate to="/signin" replace />;
}

/** Each bot has its own chats, so switching bots starts the screen afresh. */
function BotChat() {
  const [params] = useSearchParams();
  const bot = params.get("bot") ?? "";
  return <Chat key={bot} botId={bot} />;
}

export default function App() {
  const { signedIn } = useAuth();
  return (
    <Routes>
      <Route path="/" element={signedIn ? <Navigate to="/now" replace /> : <Landing />} />
      <Route path="/signin" element={signedIn ? <Navigate to="/now" replace /> : <SignIn />} />
      <Route
        element={
          <Private>
            <PreviewProvider>
              <Shell />
            </PreviewProvider>
          </Private>
        }
      >
        <Route path="/now" element={<Home />} />
        <Route path="/chat" element={<BotChat />} />
        <Route path="/chat/:id" element={<BotChat />} />
        <Route path="/usage" element={<Suspense fallback={<Loading />}><Usage /></Suspense>} />
        <Route path="/findings" element={<Findings />} />
        <Route path="/memory" element={<Memory />} />
        <Route path="/tasks" element={<Tasks />} />
        <Route path="/tasks/:id" element={<TaskDetail />} />
        <Route path="/bots" element={<Bots />} />
        <Route path="/bots/new" element={<NewBot />} />
        <Route path="/bots/:id" element={<BotPage />} />
        <Route path="/computer" element={<Computer />} />
        <Route path="/skills" element={<Skills />} />
        <Route path="/skills/teach" element={<Teach />} />
        <Route path="/trips" element={<Trips />} />
        <Route path="/team" element={<Team />} />
        <Route path="/files" element={<Files />} />
        <Route path="/apps" element={<Apps />} />
        <Route path="/apps/google" element={<GoogleCallback />} />
        <Route path="/apps/:app" element={<AppCallback />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="/settings/models" element={<Models />} />
        <Route path="/settings/plans" element={<Plans />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
