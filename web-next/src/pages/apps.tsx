import { Check, Globe, TriangleAlert } from "lucide-react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { useConfirm } from "@/components/app/confirm";
import { appIcon, ConnectButton, useConnect } from "@/components/app/connect";
import { GoogleFilesSection } from "@/components/app/google-files";
import { OwnAppsSection } from "@/components/app/own-apps";
import { Page, Rows, Section } from "@/components/app/page";
import { Badge } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { disconnect, useStore } from "@/data/store";
import type { Connection, Resource } from "@/data/types";

const NEED: Resource[] = ["connections", "bots"];
const about = (c: Connection) =>
  c.expired ? `${c.owner} ended the connection. Reconnect to use it again.` : !c.connected ? (c.available ? c.about : "This server isn’t set up for it yet.") : c.read_only ? `${c.account ? `As ${c.account}. ` : ""}It can read email, but not send it.` : c.account ? `As ${c.account}` : c.about;

export default function Apps() {
  const list = useStore((s) => s.connections);
  const connect = useConnect();
  const confirm = useConfirm();
  const isGoogle = (c: Connection) => c.id === "calendar" || c.id === "gmail";
  const bothGoogle = list.filter((c) => isGoogle(c) && c.connected).length === 2;

  const remove = (c: Connection) => {
    const both = isGoogle(c) && bothGoogle;
    const name = both ? "Google" : c.name;
    confirm.ask({
      title: `Disconnect ${name}?`, body: both ? "Google Calendar and Gmail are connected together, so both stop. Tasks and routines that use them won’t work until you connect again." : c.lose, yes: "Disconnect", no: "Keep it",
      onYes: () => void disconnect(c.id).then((r) => {
        if (!r) return;
        if (r.revoked) toast.success(`${name} is disconnected`);
        else toast.warning(`${name} is disconnected here`, { description: `${c.owner} didn’t confirm it. You can also remove Jarvis in your ${c.owner} account.`, duration: 10_000 });
      }),
    });
  };

  return (
    <Page title="Apps" need={NEED} width="narrow" description="Connect the things you already use. Jarvis only does what you allow.">
      <Rows>
        {list.map((c) => {
          const Icon = appIcon(c.id);
          return (
            <li key={c.id} className="flex flex-wrap items-center gap-x-4 gap-y-3 p-4 sm:p-5">
              <span className="grid size-11 shrink-0 place-items-center rounded-lg bg-secondary"><Icon className="size-5" aria-hidden="true" /></span>
              <div className="min-w-0 flex-1 basis-56"><h2 className="flex flex-wrap items-center gap-2 text-base font-semibold">{c.name}{c.expired ? <Badge className="bg-destructive-soft text-destructive"><TriangleAlert aria-hidden="true" />Needs reconnecting</Badge> : c.connected && <Badge className="bg-success-soft text-success"><Check aria-hidden="true" />Connected</Badge>}</h2><p className="text-muted-foreground [overflow-wrap:anywhere]">{about(c)}</p></div>
              <div className="flex flex-wrap items-center gap-2"><ConnectButton c={c} onClick={() => connect.ask(c.id)} />{c.connected && !c.expired && c.manage_url && <Button asChild variant="outline" size="sm"><a href={c.manage_url} target="_blank" rel="noopener noreferrer">{c.manage_label}</a></Button>}{c.connected && <Button variant="outline" size="sm" aria-label={`Disconnect ${c.name}`} onClick={() => remove(c)}>Disconnect</Button>}</div>
            </li>
          );
        })}
      </Rows>
      <GoogleFilesSection />
      <OwnAppsSection />
      <Section title="Any other website" className="mt-10">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-lg bg-muted p-5"><Globe className="size-5 text-link" aria-hidden="true" /><p className="min-w-0 flex-1 basis-64 text-muted-foreground">For sites with no app to connect, sign in once in the browser. Your bots can then use the site, and they never see your password.</p><Button asChild variant="outline" size="sm"><Link to="/browser">Open the browser</Link></Button></div>
      </Section>
      {connect.dialog}
      {confirm.dialog}
    </Page>
  );
}
