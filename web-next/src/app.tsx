import { Compass } from "lucide-react";
import { MotionConfig } from "motion/react";
import { lazy, Suspense, type ReactNode } from "react";
import { Link, Navigate, Route, Routes } from "react-router-dom";
import { Logo } from "@/components/app/logo";
import { NewTaskProvider } from "@/components/app/new-task";
import { EmptyState, Page } from "@/components/app/page";
import { Shell } from "@/components/app/shell";
import { Button } from "@/components/ui/button";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { useSignedIn } from "@/lib/auth";
import { settingUp } from "@/lib/setup";

const Landing = lazy(() => import("@/pages/landing"));
const Auth = lazy(() => import("@/pages/auth"));
const Home = lazy(() => import("@/pages/home"));
const Chat = lazy(() => import("@/pages/chat"));
const Tasks = lazy(() => import("@/pages/tasks"));
const TaskPage = lazy(() => import("@/pages/task"));
const Bots = lazy(() => import("@/pages/bots"));
const BotNew = lazy(() => import("@/pages/bot-new"));
const BotPage = lazy(() => import("@/pages/bot"));
const Routines = lazy(() => import("@/pages/routines"));
const Memory = lazy(() => import("@/pages/memory"));
const Files = lazy(() => import("@/pages/files"));
const Reports = lazy(() => import("@/pages/reports"));
const ReportPage = lazy(() => import("@/pages/report"));
const SharedReport = lazy(() => import("@/pages/shared-report"));
const Browser = lazy(() => import("@/pages/browser"));
const Logins = lazy(() => import("@/pages/logins"));
const Apps = lazy(() => import("@/pages/apps"));
const Usage = lazy(() => import("@/pages/usage"));
const Settings = lazy(() => import("@/pages/settings"));
const ConnectCallback = lazy(() => import("@/pages/connected"));
const Welcome = lazy(() => import("@/pages/welcome"));

const landing = () => (settingUp() ? "/welcome" : "/home");
const Private = ({ children }: { children: ReactNode }) => (useSignedIn() ? children : <Navigate to="/signin" replace />);
const Public = ({ children }: { children: ReactNode }) => (useSignedIn() ? <Navigate to={landing()} replace /> : <Suspense>{children}</Suspense>);

function NotFound() {
  return <main><Link to="/" aria-label="Jarvis, home" className="mx-auto flex w-full max-w-6xl rounded-sm px-4 pt-6 sm:px-8"><Logo /></Link><Page title="Page not found"><EmptyState icon={Compass} title="There’s nothing at this address" action={<Button asChild><Link to="/">Go to Jarvis</Link></Button>}>The link may be old or mistyped.</EmptyState></Page></main>;
}

export default function App() {
  return (
    <MotionConfig reducedMotion="user">
      <TooltipProvider>
        <Routes>
          <Route path="/" element={<Public><Landing /></Public>} />
          <Route path="/signin" element={<Public><Auth key="in" mode="signin" /></Public>} />
          <Route path="/signup" element={<Public><Auth key="up" mode="signup" /></Public>} />
          <Route path="/r" element={<Suspense><SharedReport /></Suspense>} />
          <Route path="/welcome" element={<Private><Suspense><Welcome /></Suspense></Private>} />
          <Route path="/apps/:app" element={<Private><Suspense><ConnectCallback /></Suspense></Private>} />
          <Route element={<Private><NewTaskProvider><Shell /></NewTaskProvider></Private>}>
            <Route path="/home" element={<Home />} />
            <Route path="/chat/:id?" element={<Chat />} />
            <Route path="/tasks" element={<Tasks />} />
            <Route path="/tasks/:id" element={<TaskPage />} />
            <Route path="/bots" element={<Bots />} />
            <Route path="/bots/new" element={<BotNew />} />
            <Route path="/bots/:id" element={<BotPage />} />
            <Route path="/routines" element={<Routines />} />
            <Route path="/memory" element={<Memory />} />
            <Route path="/files" element={<Files />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/reports/:id" element={<ReportPage />} />
            <Route path="/browser" element={<Browser />} />
            <Route path="/logins" element={<Logins />} />
            <Route path="/apps" element={<Apps />} />
            <Route path="/usage" element={<Usage />} />
            <Route path="/settings/:section?" element={<Settings />} />
          </Route>
          <Route path="*" element={<NotFound />} />
        </Routes>
        <Toaster position="bottom-right" mobileOffset={{ bottom: 76 }} />
      </TooltipProvider>
    </MotionConfig>
  );
}
