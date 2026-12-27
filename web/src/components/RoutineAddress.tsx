import { useState } from "react";
import { makeAddress, type Skill } from "../lib/api";

/** The private address another app calls to start a routine. It can only be seen right after it is made. */
export default function RoutineAddress({ skill, onMade }: { skill: Skill; onMade: (s: Skill) => void }) {
  const [address, setAddress] = useState("");
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");

  async function make() {
    setBusy(true);
    setNote("");
    try {
      setAddress(await makeAddress(skill.id));
      setSure(false);
      onMade({ ...skill, has_address: true });
    } catch (e) {
      setNote(e instanceof Error ? e.message : "Couldn’t make an address.");
    } finally {
      setBusy(false);
    }
  }
  const copy = () => navigator.clipboard.writeText(address).then(() => setNote("Copied."), () => setNote("Couldn’t copy it. Select the address and copy it yourself."));

  return (
    <div style={{ display: "grid", gap: 10 }}>
      {address ? (
        <>
          <label>
            <span className="lbl">Its private address</span>
            <input className="field" readOnly value={address} onFocus={(e) => e.target.select()} />
          </label>
          <p className="muted small">Copy it now, because it can’t be shown again. Paste it where your other app asks for a webhook URL. Anyone who has it can start this routine. {skill.paused && "While the routine is off, a call doesn’t start it, but you can try it on what was sent."}</p>
          <button type="button" className="btn ink" style={{ justifySelf: "start" }} onClick={() => void copy()}>Copy address</button>
        </>
      ) : sure ? (
        <>
          <p>The old address stops working at once, so you’ll have to paste the new one into your other app.</p>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <button type="button" className="btn ink" disabled={busy} onClick={() => void make()}>Make a new one</button>
            <button type="button" className="btn quiet" disabled={busy} onClick={() => setSure(false)}>Keep the old one</button>
          </div>
        </>
      ) : (
        <button type="button" className="btn quiet" style={{ justifySelf: "start" }} disabled={busy} onClick={() => (skill.has_address ? setSure(true) : void make())}>{skill.has_address ? "Lost its address? Make a new one" : "Get its address"}</button>
      )}
      {note && <p role="status" className="small">{note}</p>}
    </div>
  );
}
