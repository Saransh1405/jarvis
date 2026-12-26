import { Link, useParams } from "react-router-dom";
import RoutineCard from "../components/RoutineCard";
import { Chip, ErrorNote, Loading, Toast } from "../components/ui";
import { fetchBots, fetchSkills } from "../lib/api";
import { useLoad, useToast } from "../lib/hooks";

/** One bot and the work it repeats. */
export default function BotPage() {
  const { id = "" } = useParams();
  const { data, setData, error, loading, reload } = useLoad(async () => {
    const [bots, skills] = await Promise.all([fetchBots(), fetchSkills()]);
    const bot = bots.find((b) => b.id === id) ?? null;
    return { bot, skills: skills.filter((s) => (bot?.is_main ? !s.bot_id : s.bot_id === id)) };
  }, [id]);
  const { toast, show } = useToast();
  const bot = data?.bot;
  const link = bot && !bot.is_main ? `?bot=${encodeURIComponent(bot.id)}` : "";

  return (
    <main className="page" style={{ maxWidth: 860, margin: "0 auto" }}>
      <Link to="/bots" className="btn quiet" style={{ marginBottom: 22 }}>All bots</Link>
      {loading && !data && <Loading />}
      <ErrorNote text={error || (data && !bot ? "That bot doesn’t exist any more." : "")} />
      {error && <button className="btn quiet" onClick={() => void reload()}>Try again</button>}
      {data && bot && (
        <>
          <div className="between">
            <h1 style={{ overflowWrap: "anywhere" }}>{bot.name}</h1>
            {bot.paused && <Chip tone="fail">Paused</Chip>}
          </div>
          <p className="lead" style={{ overflowWrap: "anywhere" }}>{bot.job || (bot.is_main ? "Your main bot" : "No job set yet")}</p>
          <div className="mt" style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <Link to={`/chat${link}`} className={data.skills.length ? "btn quiet" : "btn go"}>Chat</Link>
            <Link to={`/tasks${link}`} className="btn quiet">Give it a task</Link>
            <Link to={`/findings${link}`} className="btn quiet">What it found</Link>
          </div>
          <div className="mt" style={{ display: "grid", gap: 20 }}>
            {data.skills.map((s) => (
              <RoutineCard key={s.id} skill={s} bot={bot} show={show} onChange={(saved) => setData((d) => d && { ...d, skills: d.skills.map((x) => (x.id === saved.id ? saved : x)) })} />
            ))}
          </div>
          <p className="muted small mt">
            {data.skills.length ? "Each try counts as one of your plan’s tasks for the day, and each change as one message." : <>It has no work of its own yet. Add some in <Link to="/skills">Skills</Link>.</>}
          </p>
        </>
      )}
      <Toast text={toast} />
    </main>
  );
}
