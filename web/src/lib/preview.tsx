// Sample data and local state for screens whose backend doesn't exist yet (Tasks, Bots, Skills,
// Trips, Team, Files). Everything here lives in memory for this browser tab only.
// When an API lands, replace the matching slice with calls in lib/api.ts.
import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

export type Step = { name: string; model: "Bigger model" | "Smaller model" | "No AI"; tokens: number };
export type TaskStatus = "wait" | "run" | "done" | "fail";
export type Task = {
  id: string;
  title: string;
  when: string;
  status: TaskStatus;
  at: number;
  steps: Step[];
  usual: number;
  sources: string[];
  ask?: { kind: "mail" | "cal"; title: string; text: string; yes: string };
  why?: string;
  result?: string;
  file?: string;
};
export type Skill = { id: string; name: string; steps: number; first: number; again: number; when: string; runs: number; from?: string };
export type Bot = {
  id: string;
  name: string;
  job: string;
  owner: string;
  shared: string;
  limit: number;
  spent: number;
  color: string;
  now: string;
  paused: boolean;
};
export type Offer = { id: string; kind: "flight" | "hotel"; title: string; sub: string; f1: string; f2: string; price: number; supplier: string; fee: number };

const S = (name: string, model: Step["model"], tokens: number): Step => ({ name, model, tokens });

const TASKS: Task[] = [
  {
    id: "nisha", title: "Sum up this week’s emails from Nisha", when: "Asked last night", status: "wait", at: 3, usual: 23400, file: "nisha-week.md",
    sources: ["23 emails from Nisha, 12 to 17 December", "Your calendar for today", "Memory: Nisha runs the vendor contracts"],
    ask: { kind: "cal", title: "Book a follow-up with Nisha?", text: "Today, 4:00 to 4:30 pm. She’ll get an invite.", yes: "Add to calendar" },
    steps: [S("Plan the work", "Bigger model", 2140), S("Read 23 emails, keep 6", "Smaller model", 1900), S("Write the summary", "Smaller model", 1240), S("Find a time you’re both free", "No AI", 0)],
  },
  {
    id: "arjun", title: "Reply to Arjun about the rent", when: "From your inbox, 20 minutes ago", status: "wait", at: 2, usual: 6200,
    sources: ["3 emails from Arjun", "Memory: Arjun is your landlord"],
    ask: { kind: "mail", title: "Send this reply to Arjun?", text: "Hi Arjun,\n\nRent will go out on the 1st as usual. Could someone look at the kitchen tap this week? It’s still dripping.\n\nThanks", yes: "Send" },
    steps: [S("Read the thread", "Smaller model", 620), S("Draft a reply", "Smaller model", 540), S("Send it", "No AI", 0)],
  },
  {
    id: "goa", title: "Plan the Goa trip for March", when: "Started just now", status: "run", at: 1, usual: 19800, file: "goa-plan.md",
    sources: ["Train timetables for Bangalore to Goa", "Your calendar for March", "Memory: you’d rather take the train"],
    steps: [S("Plan the steps", "Bigger model", 1900), S("Compare train times", "Smaller model", 820), S("Check your calendar", "No AI", 0), S("Draft the itinerary", "Smaller model", 1450)],
  },
  {
    id: "dentist", title: "Find a dentist nearby", when: "Yesterday", status: "fail", at: 1, usual: 6600, why: "The clinic’s website didn’t load after three tries.",
    sources: ["Three clinic websites, one of which didn’t load"],
    steps: [S("Plan the steps", "Bigger model", 980), S("Read clinic websites", "Smaller model", 410), S("Compare opening hours", "Smaller model", 360)],
  },
  {
    id: "bills", title: "Bills due this week", when: "Yesterday, from a skill", status: "done", at: 2, usual: 4300, result: "Electricity ₹1,840 due Monday. Broadband ₹799 due Thursday.",
    sources: ["Bill emails from the last 30 days"], steps: [S("Search mail for bills", "No AI", 0), S("List the due dates", "No AI", 0)],
  },
  {
    id: "laptops", title: "Compare three laptops under ₹80,000", when: "Wednesday", status: "done", at: 3, usual: 11800, file: "laptops.csv", result: "Saved a comparison table to Files.",
    sources: ["Three product pages", "Two review sites"],
    steps: [S("Plan the steps", "Bigger model", 1300), S("Read three product pages", "Smaller model", 1240), S("Fill in the comparison", "Smaller model", 560)],
  },
];

const SKILLS: Skill[] = [
  { id: "k1", name: "Bills due this week", steps: 2, first: 4300, again: 0, when: "Mondays, 9:00 am", runs: 6, from: "bills" },
  { id: "k2", name: "Sum up unread email", steps: 3, first: 6800, again: 1400, when: "Every day, 8:00 am", runs: 14 },
  { id: "k3", name: "Weekly expense report", steps: 6, first: 2600, again: 0, when: "Fridays, 6:00 pm", runs: 3 },
];

const BOTS: Bot[] = [
  { id: "jarvis", name: "Jarvis", job: "Your personal bot", owner: "You", shared: "Only you", limit: 100, spent: 46, color: "#2038d6", now: "Planning the Goa trip in its browser", paused: false },
  { id: "launch", name: "Launch Bot", job: "Runs product launches", owner: "Nisha", shared: "Product team", limit: 250, spent: 212, color: "#e0663f", now: "Waiting for 2 approvals on shelf cards", paused: false },
  { id: "inbox", name: "Inbox Bot", job: "Keeps the team inbox tidy", owner: "Meera", shared: "Product team", limit: 50, spent: 8, color: "#1a9a8a", now: "Next run today at 6:00 pm", paused: false },
];

export const OFFERS: Offer[] = [
  { id: "f1", kind: "flight", title: "Bangalore to Goa, Fri 13 March", sub: "Skyway 214, 7:20 am, non-stop", f1: "Bag: 15 kg included, extra 5 kg is ₹1,800", f2: "Cancel for ₹3,000 until 2 hours before", price: 4650, supplier: "Skyway", fee: 3000 },
  { id: "f2", kind: "flight", title: "Bangalore to Goa, Fri 13 March", sub: "BlueJet 908, 1:45 pm, non-stop", f1: "Bag: 7 kg cabin only, 15 kg is ₹2,100", f2: "Cancel for ₹3,500 until 3 hours before", price: 3890, supplier: "BlueJet", fee: 3500 },
  { id: "h1", kind: "hotel", title: "Palm Courtyard, Assagao", sub: "3 nights, 13 to 16 March, breakfast", f1: "Free cancellation until 10 March", f2: "1.2 km to the beach", price: 14400, supplier: "StayWell", fee: 0 },
  { id: "h2", kind: "hotel", title: "Tidewater Inn, Benaulim", sub: "3 nights, 13 to 16 March", f1: "Pay the hotel ₹2,000 if you cancel", f2: "On the beach", price: 11200, supplier: "StayWell", fee: 2000 },
];

export const FILES = [
  { name: "nisha-week.md", kind: "Summary", from: "nisha", lines: ["Vendor contract renewal is due Monday; Nisha wants your sign-off.", "Shelf cards are approved. Print run starts Thursday.", "Budget review moved to the 23rd.", "She asked twice about the launch email."] },
  { name: "goa-plan.md", kind: "Plan", from: "goa", lines: ["Fri 13 March: Coast Express, 8:10 pm, sleeper.", "Sat to Mon: North Goa, stay in Assagao.", "Mon 16 March: back by the evening train."] },
  { name: "laptops.csv", kind: "Table", from: "laptops", lines: ["Model, Price, Battery, Weight", "Aero 14, ₹74,990, 11 h, 1.3 kg", "Vector 15, ₹78,500, 8 h, 1.8 kg", "Nimbus 13, ₹69,900, 13 h, 1.1 kg"] },
];

type Store = {
  tasks: Task[];
  skills: Skill[];
  bots: Bot[];
  cart: string[];
  booked: string[];
  cancelled: string[];
  setTasks: (f: (t: Task[]) => Task[]) => void;
  setSkills: (f: (s: Skill[]) => Skill[]) => void;
  setBots: (f: (b: Bot[]) => Bot[]) => void;
  setCart: (f: (c: string[]) => string[]) => void;
  setBooked: (f: (c: string[]) => string[]) => void;
  setCancelled: (f: (c: string[]) => string[]) => void;
  addTask: (title: string) => string;
};

const Ctx = createContext<Store | null>(null);

export function PreviewProvider({ children }: { children: ReactNode }) {
  const [tasks, setTasks] = useState(TASKS);
  const [skills, setSkills] = useState(SKILLS);
  const [bots, setBots] = useState(BOTS);
  const [cart, setCart] = useState<string[]>([]);
  const [booked, setBooked] = useState<string[]>([]);
  const [cancelled, setCancelled] = useState<string[]>([]);
  const value = useMemo<Store>(
    () => ({
      tasks, skills, bots, cart, booked, cancelled, setTasks, setSkills, setBots, setCart, setBooked, setCancelled,
      addTask: (title) => {
        const id = `t${Date.now()}`;
        setTasks((t) => [
          { id, title, when: "Started just now", status: "run", at: 1, usual: 9000, sources: ["Your request"],
            steps: [S("Plan the steps", "Bigger model", 1200), S("Do the work", "Smaller model", 900), S("Write it up", "Smaller model", 600)] },
          ...t,
        ]);
        return id;
      },
    }),
    [tasks, skills, bots, cart, booked, cancelled],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function usePreview(): Store {
  const s = useContext(Ctx);
  if (!s) throw new Error("usePreview outside PreviewProvider");
  return s;
}

export const usedTokens = (t: Task) => t.steps.slice(0, t.at).reduce((a, s) => a + s.tokens, 0);
